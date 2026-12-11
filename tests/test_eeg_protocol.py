"""Socket-level acceptance tests for the EEG dyad mode.

These clients are Flask-SocketIO test clients with separate HTTP sessions.
They are not a browser and not an amplifier.
"""
import csv
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from eeg.runtime import clear, configure
from game_session import GameSession, user_sessions
from web_app import app, socketio


FORBIDDEN_WORKER_KEYS = {
    'target_area', 'highlight', 'puzzle_id', 'condition_view', 'condition_confusion',
    'similar_pieces', 'tiles', 'positions', 'steps', 'target_piece', 'shared_view',
    'factor_view', 'factor_confusion', 'factors_locked',
}


def read_csv(path):
    with open(path, encoding='utf-8', newline='') as handle:
        return list(csv.DictReader(handle))


def packet_states(packets):
    return [packet['args'][0] for packet in packets if packet['name'] == 'eeg_state']


class EEGSocketTest(unittest.TestCase):
    def setUp(self):
        self.sockets = []
        self._tmp = None
        clear()
        user_sessions.clear()
        app.config['EEG_MODE'] = False
        app.config['AUTO_START_MODE'] = None
        app.config['RUN_STUDY_MODE'] = False
        app.config['TESTING'] = True

    def tearDown(self):
        for sock in self.sockets:
            try:
                sock.disconnect()
            except Exception:
                pass
        clear()
        user_sessions.clear()
        app.config['EEG_MODE'] = False
        if self._tmp is not None:
            self._tmp.cleanup()

    def connect(self):
        http = app.test_client()
        with http.session_transaction() as sess:
            sess['game_session_id'] = self.room
        sock = socketio.test_client(app, flask_test_client=http)
        self.sockets.append(sock)
        return sock

    def emit(self, sock, name, extra=None):
        data = {'flask_game_session_id': self.room}
        if extra:
            data.update(extra)
        sock.emit(name, data)

    def take(self, sock):
        return list(sock.get_received() or [])

    def begin(self, order, run_id='run', pair_id='pair', lsl='simulate', log_dir=None):
        self.room = 'eeg-room'
        if log_dir is None:
            self._tmp = tempfile.TemporaryDirectory()
            log_dir = self._tmp.name
        self.protocol = configure(
            pair_id=pair_id,
            run_id=run_id,
            room_id=self.room,
            lsl_mode=lsl,
            order=order,
            log_dir=log_dir,
        )
        app.config['EEG_MODE'] = True
        self.helper = self.connect()
        self.worker = self.connect()
        self.emit(self.helper, 'join_as_helper')
        self.emit(self.worker, 'join_as_worker')
        self.take(self.helper)
        self.take(self.worker)
        return self.protocol

    def assert_worker_hidden(self, packets):
        for state in packet_states(packets):
            self.assertTrue(FORBIDDEN_WORKER_KEYS.isdisjoint(state))

    def test_wrong_then_right_sample(self):
        sample = ROOT / 'examples' / 'eeg_sample'
        if sample.exists():
            for child in sample.iterdir():
                if child.is_file():
                    child.unlink()
        sample.mkdir(parents=True, exist_ok=True)
        self.begin(['shared_high'], run_id='sample-wrong-then-right', pair_id='sample-pair', log_dir=sample)
        self.emit(self.helper, 'start_trial')
        self.assert_worker_hidden(self.take(self.worker))
        self.take(self.helper)
        self.emit(self.helper, 'target_rendered', {
            'step_index': 1, 'client_op_id': 'render-1',
            'client_time_ms': 111, 'client_perf_ms': 5.5,
        })
        self.take(self.helper)
        self.emit(self.worker, 'preselect_piece', {
            'piece_idx': 7, 'step_index': 1, 'client_op_id': 'pre-y',
            'client_time_ms': 200, 'client_perf_ms': 20,
        })
        self.emit(self.worker, 'preselect_piece', {
            'piece_idx': 7, 'step_index': 1, 'client_op_id': 'pre-y-repeat',
            'client_time_ms': 210, 'client_perf_ms': 21,
        })
        self.emit(self.worker, 'preselect_piece', {
            'piece_idx': 6, 'step_index': 1, 'client_op_id': 'pre-x',
            'client_time_ms': 230, 'client_perf_ms': 23,
        })
        hidden = self.take(self.helper)
        blob = json.dumps(hidden, ensure_ascii=False)
        self.assertNotIn('current_preselect', blob)
        self.assertNotIn('first_preselect', blob)
        self.assertNotIn('reselect', blob)
        self.assertNotIn('"piece": 7', blob)
        self.assertNotIn('[7]', blob)
        self.emit(self.worker, 'place_piece', {
            'piece_idx': 6, 'x': 3, 'y': 1, 'step_index': 1, 'client_op_id': 'submit-1',
            'client_time_ms': 300, 'client_perf_ms': 30,
        })
        shown = packet_states(self.take(self.helper))
        self.assertTrue(shown)
        self.assertEqual(shown[-1]['work_area'][1][3], 6)
        self.assertNotIn('current_preselect', shown[-1])
        self.assertEqual(shown[-1]['step_index'], 2)
        self.assertEqual(shown[-1]['button'], 'wait')

        events = read_csv(self.protocol.events_path)
        kinds = [row['event_type'] for row in events]
        self.assertEqual(kinds, [
            'trial_start', 'target_presented', 'target_rendered',
            'first_preselect', 'reselect', 'submit', 'step_end', 'target_presented',
        ])
        preselect, reselect, submit = events[3], events[4], events[5]
        self.assertEqual(preselect['piece_idx'], '7')
        self.assertEqual(reselect['piece_idx'], '6')
        self.assertEqual(submit['piece_idx'], '6')
        self.assertEqual(submit['col'], '3')
        self.assertEqual(submit['row'], '1')
        self.assertEqual(submit['col_1based'], '4')
        self.assertEqual(submit['row_1based'], '2')
        self.assertEqual(events[1]['client_time_ms'], '')
        self.assertEqual(events[2]['client_time_ms'], '111')
        self.assertEqual(events[1]['server_clock'], 'server_local')
        self.assertEqual(events[2]['client_clock'], 'browser_date')
        self.assertNotIn('clock_delta', events[0])

        steps = read_csv(self.protocol.steps_path)
        first = steps[0]
        self.assertEqual(first['run_id'], 'sample-wrong-then-right')
        self.assertEqual(first['step_index'], '1')
        self.assertEqual(first['first_preselect_piece'], '7')
        self.assertEqual(first['first_preselect_matches_target'], 'false')
        self.assertEqual(first['submit_piece_correct'], 'true')
        self.assertEqual(first['submit_position_correct'], 'true')
        self.assertEqual(first['reselect_count'], '1')
        self.assertEqual(first['missing_preselect'], 'false')
        self.assertEqual(first['missing_submit'], 'false')
        self.assertEqual(steps[1]['first_preselect_piece'], '')
        self.assertEqual(steps[1]['missing_preselect'], '')

    def test_wrong_placement_stays_until_it_matches(self):
        self.begin(['shared_high'], run_id='stay')
        self.emit(self.helper, 'start_trial')
        self.take(self.helper)
        self.take(self.worker)
        self.emit(self.worker, 'preselect_piece', {'piece_idx': 6, 'step_index': 1, 'client_op_id': 'pre'})
        self.emit(self.worker, 'place_piece', {
            'piece_idx': 6, 'x': 4, 'y': 1, 'step_index': 1, 'client_op_id': 'wrong-cell',
        })
        stayed_worker = packet_states(self.take(self.worker))[-1]
        self.assertEqual(stayed_worker['current_attempt'], {'piece': 6, 'col': 4, 'row': 1})
        stayed = packet_states(self.take(self.helper))[-1]
        self.assertEqual(stayed['step_index'], 1)
        self.assertEqual(stayed['button'], 'wait')
        self.assertEqual(stayed['work_area'][1][4], 6)
        self.emit(self.worker, 'remove_piece', {'x': 4, 'y': 1, 'step_index': 1, 'client_op_id': 'undo'})
        removed = packet_states(self.take(self.helper))[-1]
        self.assertEqual(removed['step_index'], 1)
        self.assertIsNone(removed['work_area'][1][4])
        self.emit(self.worker, 'place_piece', {
            'piece_idx': 6, 'x': 3, 'y': 1, 'step_index': 1, 'client_op_id': 'right-cell',
        })
        moved_on = packet_states(self.take(self.helper))[-1]
        self.assertEqual(moved_on['step_index'], 2)
        self.assertEqual(moved_on['work_area'][1][3], 6)
        steps = read_csv(self.protocol.steps_path)
        self.assertEqual(steps[0]['first_submit_col'], '4')
        self.assertEqual(steps[0]['submit_position_correct'], 'false')
        self.assertEqual(steps[0]['missing_submit'], 'false')

    def test_piece_and_position_are_separate(self):
        self.begin(['shared_high'], run_id='piece-pos')
        self.emit(self.helper, 'start_trial')
        self.take(self.helper)
        self.take(self.worker)
        self.emit(self.worker, 'preselect_piece', {'piece_idx': 6, 'step_index': 1, 'client_op_id': 'pre'})
        self.emit(self.worker, 'place_piece', {
            'piece_idx': 6, 'x': 4, 'y': 1, 'step_index': 1, 'client_op_id': 'sub',
        })
        worker_packets = self.take(self.worker)
        helper_packets = self.take(self.helper)
        self.assert_worker_hidden(worker_packets)
        for packet in worker_packets + helper_packets:
            if packet['name'] == 'action_result':
                self.assertNotIn('正确', packet['args'][0]['message'])
            if packet['name'] == 'eeg_state':
                self.assertNotIn('正确位置', packet['args'][0].get('status_text', ''))
        steps = read_csv(self.protocol.steps_path)
        self.assertEqual(steps[0]['submit_piece_correct'], 'true')
        self.assertEqual(steps[0]['submit_position_correct'], 'false')
        self.assertEqual(steps[0]['first_submit_col'], '4')
        self.assertEqual(steps[0]['first_submit_row'], '1')

    def test_view_refresh_and_worker_never_receives_target(self):
        self.begin(['shared_high', 'noshared_low'], run_id='view-run', pair_id='view-pair')
        self.emit(self.helper, 'start_trial')
        self.assert_worker_hidden(self.take(self.worker))
        self.take(self.helper)
        self.emit(self.worker, 'preselect_piece', {'piece_idx': 6, 'step_index': 1, 'client_op_id': 'pre'})
        self.emit(self.worker, 'place_piece', {
            'piece_idx': 6, 'x': 3, 'y': 1, 'step_index': 1, 'client_op_id': 'sub',
        })
        shared = packet_states(self.take(self.helper))[-1]
        self.assertIsNotNone(shared['work_area'])
        self.assertEqual(shared['work_area'][1][3], 6)
        self.helper.disconnect()
        self.worker.disconnect()
        self.sockets.remove(self.helper)
        self.sockets.remove(self.worker)
        self.helper = self.connect()
        self.worker = self.connect()
        self.emit(self.helper, 'join_as_helper')
        self.emit(self.worker, 'join_as_worker')
        restored_helper = packet_states(self.take(self.helper))[-1]
        restored_worker = packet_states(self.take(self.worker))[-1]
        self.assertEqual(restored_helper['work_area'][1][3], 6)
        self.assertEqual(restored_worker['step_index'], 2)
        self.assertTrue(FORBIDDEN_WORKER_KEYS.isdisjoint(restored_worker))
        for _ in range(4):
            step = self.protocol.snapshot('helper')['step_index']
            self.emit(self.helper, 'advance_step', {'step_index': step} if step else {})
            self.take(self.helper)
            self.take(self.worker)
        self.emit(self.helper, 'start_trial')
        self.assert_worker_hidden(self.take(self.worker))
        self.take(self.helper)
        self.emit(self.worker, 'preselect_piece', {'piece_idx': 7, 'step_index': 1, 'client_op_id': 'lure'})
        self.emit(self.worker, 'place_piece', {
            'piece_idx': 7, 'x': 0, 'y': 0, 'step_index': 1, 'client_op_id': 'lure-sub',
        })
        hidden = packet_states(self.take(self.helper))[-1]
        self.assertIsNone(hidden['work_area'])
        self.assertNotEqual(hidden['highlight']['piece'], 7)
        placed = [cell for row in hidden['target_area'] for cell in row]
        self.assertNotIn(7, placed)
        self.assert_worker_hidden(self.take(self.worker))

    def test_cross_step_correction_and_omission(self):
        self.begin(['shared_low'], run_id='cross')
        self.emit(self.helper, 'start_trial')
        self.take(self.helper)
        self.take(self.worker)
        self.emit(self.worker, 'preselect_piece', {'piece_idx': 15, 'step_index': 1, 'client_op_id': 'pre1'})
        self.emit(self.worker, 'place_piece', {
            'piece_idx': 15, 'x': 3, 'y': 1, 'step_index': 1, 'client_op_id': 'sub1',
        })
        self.take(self.worker)
        before = len(read_csv(self.protocol.events_path))
        self.emit(self.worker, 'move_piece', {
            'from_x': 3, 'from_y': 1, 'to_x': 0, 'to_y': 0, 'step_index': 2, 'client_op_id': 'mv',
        })
        self.emit(self.worker, 'remove_piece', {'x': 3, 'y': 1, 'step_index': 2, 'client_op_id': 'rm'})
        events = read_csv(self.protocol.events_path)
        self.assertEqual(len(events), before)
        self.assertFalse(any(row['event_type'].startswith('correction_') for row in events))
        self.assertFalse(any(row['event_type'] == 'first_preselect' and row['step_index'] == '2' for row in events))
        steps = read_csv(self.protocol.steps_path)
        self.assertEqual(steps[0]['first_preselect_piece'], '15')
        self.assertEqual(steps[0]['first_submit_col'], '3')
        self.assertEqual(steps[0]['first_submit_row'], '1')
        self.assertEqual(steps[0]['final_col'], '3')
        self.assertEqual(steps[0]['final_row'], '1')
        self.assertEqual(steps[0]['correction_count'], '0')
        self.assertEqual(steps[1]['first_preselect_piece'], '')
        self.assertEqual(steps[1]['missing_preselect'], '')

    def test_duplicate_submit_and_rejoin_keeps_first_preselect(self):
        self.begin(['shared_high'], run_id='dup')
        self.emit(self.helper, 'start_trial')
        self.take(self.helper)
        self.take(self.worker)
        self.emit(self.worker, 'preselect_piece', {'piece_idx': 7, 'step_index': 1, 'client_op_id': 'pre'})
        self.worker.disconnect()
        self.sockets.remove(self.worker)
        self.worker = self.connect()
        self.emit(self.worker, 'join_as_worker')
        restored = packet_states(self.take(self.worker))[-1]
        self.assertEqual(restored['current_preselect'], 7)
        self.assertEqual(restored['step_index'], 1)
        self.assertTrue(FORBIDDEN_WORKER_KEYS.isdisjoint(restored))
        submit = {'piece_idx': 6, 'x': 3, 'y': 1, 'step_index': 1, 'client_op_id': 'same-submit'}
        self.emit(self.worker, 'place_piece', submit)
        self.emit(self.worker, 'place_piece', dict(submit))
        events = read_csv(self.protocol.events_path)
        submits = [row for row in events if row['event_type'] == 'submit']
        self.assertEqual(len(submits), 1)
        self.assertEqual(submits[0]['placement_id'], 'p000001')
        steps = read_csv(self.protocol.steps_path)
        self.assertEqual(steps[0]['first_preselect_piece'], '7')
        helper_now = self.protocol.snapshot('helper')
        self.assertNotIn('current_preselect', helper_now)

    def test_rejections_do_not_invent_events(self):
        self.begin(['shared_high'], run_id='reject')
        self.emit(self.helper, 'start_trial')
        self.take(self.helper)
        self.take(self.worker)
        before = len(read_csv(self.protocol.events_path))
        self.emit(self.worker, 'advance_step', {'step_index': 1})
        self.emit(self.helper, 'preselect_piece', {'piece_idx': 7, 'step_index': 1, 'client_op_id': 'nope'})
        self.emit(self.worker, 'preselect_piece', {'piece_idx': 99, 'step_index': 1, 'client_op_id': 'bad-piece'})
        self.emit(self.worker, 'place_piece', {
            'piece_idx': 6, 'x': 9, 'y': 1, 'step_index': 1, 'client_op_id': 'bad-cell',
        })
        self.emit(self.helper, 'advance_step', {'step_index': 1})
        self.emit(self.worker, 'preselect_piece', {'piece_idx': 6, 'step_index': 1, 'client_op_id': 'stale'})
        after = read_csv(self.protocol.events_path)
        self.assertEqual(len(after), before + 2)  # step_end and the next target_presented
        self.assertEqual(after[-2]['event_type'], 'step_end')
        steps = read_csv(self.protocol.steps_path)
        self.assertEqual(steps[1]['first_preselect_piece'], '')
        worker_result = [p for p in self.take(self.worker) if p['name'] == 'action_result']
        self.assertTrue(any(not item['args'][0]['success'] for item in worker_result))

    def test_second_worker_is_refused_until_disconnect(self):
        self.begin(['shared_low'], run_id='lock')
        extra = self.connect()
        self.emit(extra, 'join_as_worker')
        names = [packet['name'] for packet in self.take(extra)]
        self.assertIn('error', names)
        extra.disconnect()
        self.sockets.remove(extra)

    def test_full_schedule_and_simulated_markers(self):
        order = ['shared_low', 'shared_high', 'noshared_low', 'noshared_high']
        self.begin(order, run_id='full-run', pair_id='full-pair')
        for puzzle in self.protocol.puzzles:
            self.emit(self.helper, 'start_trial')
            started = self.take(self.worker)
            self.assertNotIn('trial_started', [packet['name'] for packet in started])
            self.assert_worker_hidden(started)
            self.take(self.helper)
            for index, step in enumerate(puzzle['steps'], start=1):
                self.emit(self.worker, 'preselect_piece', {
                    'piece_idx': step['piece'], 'step_index': index,
                    'client_op_id': f"pre-{puzzle['puzzle_id']}-{index}",
                })
                self.emit(self.worker, 'place_piece', {
                    'piece_idx': step['piece'], 'x': step['col'], 'y': step['row'], 'step_index': index,
                    'client_op_id': f"sub-{puzzle['puzzle_id']}-{index}",
                })
                self.assert_worker_hidden(self.take(self.worker))
                helper_state = packet_states(self.take(self.helper))[-1]
                if puzzle['condition_view'] == 'shared':
                    self.assertIsNotNone(helper_state['work_area'])
                else:
                    self.assertIsNone(helper_state['work_area'])
        self.assertEqual(self.protocol.phase, 'done')
        events = read_csv(self.protocol.events_path)
        steps = read_csv(self.protocol.steps_path)
        self.assertEqual(len(steps), 16)
        self.assertTrue(all(row['submit_piece_correct'] == 'true' for row in steps))
        self.assertTrue(all(row['submit_position_correct'] == 'true' for row in steps))
        self.assertTrue(all(row['missing_submit'] == 'false' for row in steps))
        marker_ids = []
        for line in (self.protocol.log_dir / 'markers.jsonl').read_text(encoding='utf-8').splitlines():
            if line.strip():
                marker = json.loads(line)
                marker_ids.append(marker['event_id'])
                self.assertEqual(marker['time_meaning'], 'server_emit')
        self.assertEqual(marker_ids, [row['event_id'] for row in events])
        manifest = json.loads(self.protocol.manifest_path.read_text(encoding='utf-8'))
        self.assertEqual(manifest['puzzle_version'], 'eeg-demo-1')
        self.assertEqual(manifest['condition_order'], order)
        self.assertEqual(manifest['lsl']['status'], 'simulated')
        self.assertIn('spiral_lines_ccw', json.dumps(manifest['similarity_notes']))

    def test_helper_buttons_choose_the_condition(self):
        self.begin(['shared_low'])
        self.emit(self.helper, 'start_trial', {'puzzle_id': 'not-a-condition'})
        self.assertFalse(packet_states(self.take(self.helper)))
        self.emit(self.helper, 'start_trial', {'puzzle_id': 'noshared_high'})
        self.assert_worker_hidden(self.take(self.worker))
        helper = packet_states(self.take(self.helper))[-1]
        self.assertEqual(helper['factor_view'], 'noshared')
        self.assertEqual(helper['factor_confusion'], 'high')
        self.assertTrue(helper['factors_locked'])
        self.assertIsNone(helper['work_area'])
        self.assertEqual(helper['highlight']['piece'], 6)
        for _ in range(4):
            self.emit(self.helper, 'advance_step')
            self.take(self.helper)
            self.take(self.worker)
        self.emit(self.helper, 'start_trial', {'puzzle_id': 'shared_low'})
        helper = packet_states(self.take(self.helper))[-1]
        self.assertEqual(helper['factor_view'], 'shared')
        self.assertEqual(helper['factor_confusion'], 'low')
        self.assertEqual(helper['highlight']['piece'], 15)
        self.assertEqual(helper['trial_index'], 2)
        self.assertIsNotNone(helper['work_area'])

    def test_pages_do_not_embed_the_target(self):
        self.begin(['shared_high'], run_id='pages')
        worker = app.test_client().get('/worker?session=eeg-room')
        helper = app.test_client().get('/helper?session=eeg-room')
        self.assertEqual(worker.status_code, 200)
        self.assertEqual(helper.status_code, 200)
        worker_html = worker.get_data(as_text=True)
        helper_html = helper.get_data(as_text=True)
        self.assertIn('执行者 B', worker_html)
        self.assertIn('指导者 A', helper_html)
        self.assertIn('实验因素', helper_html)
        self.assertIn('低混淆', helper_html)
        self.assertNotIn('实验因素', worker_html)
        self.assertNotIn('target_area', worker_html)
        self.assertNotIn('similar_pieces', worker_html)
        self.assertNotIn('similar_pieces', helper_html)
        self.assertNotIn('shared_high', worker_html)


    def test_live_starts_shuffle_layout_without_telling_worker(self):
        import random
        from eeg.protocol import _shuffle_puzzle

        self.begin(['shared_high'])
        puzzle = self.protocol.catalog['shared_high']
        layouts = set()
        for seed in range(40):
            shuffled = _shuffle_puzzle(puzzle, random.Random(seed))
            layout = tuple((step['piece'], step['col'], step['row']) for step in shuffled['steps'])
            layouts.add(layout)
            self.assertEqual(len({(step['col'], step['row']) for step in shuffled['steps']}), 4)
            for step in shuffled['steps']:
                self.assertNotIn(step['piece'], step['similar_pieces'])
                self.assertTrue(0 <= step['col'] < 6 and 0 <= step['row'] < 6)
        self.assertGreater(len(layouts), 1)

        self.emit(self.helper, 'start_trial', {'puzzle_id': 'shared_high', 'shuffle': True})
        worker_packets = self.take(self.worker)
        self.assert_worker_hidden(worker_packets)
        worker = packet_states(worker_packets)[-1]
        self.assertEqual(sorted(worker['piece_order']), list(range(24)))
        helper = packet_states(self.take(self.helper))[-1]
        placed = [
            (col, row, piece)
            for row, line in enumerate(helper['target_area'])
            for col, piece in enumerate(line)
            if piece is not None
        ]
        self.assertEqual(len(placed), 4)


class LegacyModeTest(unittest.TestCase):
    def setUp(self):
        clear()
        user_sessions.clear()
        app.config['EEG_MODE'] = False
        app.config['AUTO_START_MODE'] = None
        app.config['SHARED_VIEW_ENABLED'] = True
        app.config['RUN_STUDY_MODE'] = False
        self.sockets = []

    def tearDown(self):
        for sock in self.sockets:
            try:
                sock.disconnect()
            except Exception:
                pass
        clear()
        user_sessions.clear()

    def test_place_piece_still_waits_for_helper(self):
        game = GameSession('legacy', 'human', 'human', True)
        self.assertIsNone(game.eeg)
        ok, _message = game.place_piece(0, 0, 0)
        self.assertTrue(ok)
        self.assertTrue(game.waiting_for_helper)
        ok_again, message = game.place_piece(1, 1, 0)
        self.assertFalse(ok_again)
        self.assertIn('helper', message.lower())

    def test_human_human_socket_still_places(self):
        room = 'legacy-room'
        def connect():
            http = app.test_client()
            with http.session_transaction() as sess:
                sess['game_session_id'] = room
            sock = socketio.test_client(app, flask_test_client=http)
            self.sockets.append(sock)
            return sock
        helper = connect()
        worker = connect()
        join = {
            'flask_game_session_id': room,
            'worker_mode': 'human',
            'helper_mode': 'human',
            'shared_view': True,
        }
        helper.emit('join_as_helper', join)
        worker.emit('join_as_worker', join)
        helper.get_received()
        worker.get_received()
        helper.emit('start_trial', {'flask_game_session_id': room})
        started = worker.get_received()
        self.assertTrue(any(packet['name'] == 'trial_started' for packet in started))
        worker.emit('place_piece', {'flask_game_session_id': room, 'piece_idx': 1, 'x': 0, 'y': 1})
        helper_packets = helper.get_received()
        self.assertTrue(any(packet['name'] == 'work_area_updated' for packet in helper_packets))
        worker.emit('place_piece', {'flask_game_session_id': room, 'piece_idx': 2, 'x': 1, 'y': 1})
        results = [packet for packet in worker.get_received() if packet['name'] == 'action_result']
        self.assertTrue(results)
        self.assertFalse(results[-1]['args'][0]['success'])


if __name__ == '__main__':
    unittest.main()
