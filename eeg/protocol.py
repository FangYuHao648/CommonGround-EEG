"""Step protocol, role-filtered views, and CSV export for one EEG run.

Clocks are stored side by side. This module never subtracts a browser clock
from the server clock. ``final_*`` follows the first submission after later
moves; removing or replacing that placement clears ``final_*`` and leaves the
first-submission columns unchanged.
"""
import csv
import json
import random
import threading
import time
from copy import deepcopy
from datetime import datetime
from pathlib import Path

from puzzle_constants import GRID_SIZE, NUM_PIECES, TILE_PATTERNS

from eeg.lsl_markers import MarkerSink


HERE = Path(__file__).resolve().parent

EVENT_FIELDS = [
    'event_id', 'pair_id', 'run_id', 'room_id', 'trial_index', 'puzzle_id', 'step_index',
    'role', 'event_type', 'condition_view', 'condition_confusion',
    'client_time_ms', 'client_perf_ms', 'client_clock',
    'server_time_unix', 'server_time_iso', 'server_clock',
    'piece_idx', 'piece_pattern', 'col', 'row', 'col_1based', 'row_1based',
    'placement_id', 'affected_placement_id', 'affected_step_index', 'client_op_id',
    'puzzle_version', 'lsl_status', 'lsl_time_meaning',
]

STEP_FIELDS = [
    'pair_id', 'run_id', 'room_id', 'trial_index', 'puzzle_id', 'step_index',
    'condition_view', 'condition_confusion',
    'target_piece', 'target_pattern', 'target_col', 'target_row',
    'target_col_1based', 'target_row_1based',
    'first_preselect_piece',
    'first_submit_piece', 'first_submit_col', 'first_submit_row',
    'first_submit_col_1based', 'first_submit_row_1based',
    'final_piece', 'final_col', 'final_row', 'final_col_1based', 'final_row_1based',
    'reselect_count', 'correction_count',
    'first_preselect_matches_target', 'submit_piece_correct', 'submit_position_correct',
    'missing_preselect', 'missing_submit', 'puzzle_version',
]

WORKER_FORBIDDEN = {
    'target_area', 'highlight', 'puzzle_id', 'condition_view', 'condition_confusion',
    'similar_pieces', 'tiles', 'positions', 'steps', 'target_piece', 'shared_view',
    'factor_view', 'factor_confusion', 'factors_locked',
}


def pattern_name(piece):
    if piece is None:
        return ''
    return TILE_PATTERNS[int(piece)][1]


def load_materials(puzzles_path=None, schedule_path=None, order=None):
    puzzles_path = Path(puzzles_path or HERE / 'puzzles.json')
    schedule_path = Path(schedule_path or HERE / 'schedule.json')
    with puzzles_path.open(encoding='utf-8') as handle:
        document = json.load(handle)
    with schedule_path.open(encoding='utf-8') as handle:
        schedule = json.load(handle)
    if schedule.get('puzzle_version') != document.get('puzzle_version'):
        raise ValueError('schedule puzzle_version does not match puzzles')
    by_id = {puzzle['puzzle_id']: puzzle for puzzle in document['puzzles']}
    chosen = list(order or schedule['order'])
    if not chosen:
        raise ValueError('condition order is empty')
    puzzles = []
    for puzzle_id in chosen:
        if puzzle_id not in by_id:
            raise ValueError(f'Unknown puzzle id: {puzzle_id}')
        puzzles.append(deepcopy(by_id[puzzle_id]))
    _validate([deepcopy(puzzle) for puzzle in by_id.values()])
    return document, schedule, puzzles


def _validate(puzzles):
    cells = [(step['col'], step['row']) for step in puzzles[0]['steps']]
    if not cells:
        raise ValueError('puzzle has no steps')
    for puzzle in puzzles:
        if puzzle['condition_view'] not in ('shared', 'noshared'):
            raise ValueError(f"{puzzle['puzzle_id']} has an unknown view")
        if puzzle['condition_confusion'] not in ('low', 'high'):
            raise ValueError(f"{puzzle['puzzle_id']} has an unknown confusion level")
        if [(step['col'], step['row']) for step in puzzle['steps']] != cells:
            raise ValueError(f"{puzzle['puzzle_id']} does not use the shared demo layout")
        targets = [step['piece'] for step in puzzle['steps']]
        if len(set(targets)) != len(targets):
            raise ValueError(f"{puzzle['puzzle_id']} repeats a target")
        for step in puzzle['steps']:
            if not (0 <= step['piece'] < NUM_PIECES):
                raise ValueError(f"{puzzle['puzzle_id']} has a piece outside the library")
            if not (0 <= step['col'] < GRID_SIZE and 0 <= step['row'] < GRID_SIZE):
                raise ValueError(f"{puzzle['puzzle_id']} has a cell outside the board")
            for similar in step.get('similar_pieces', []):
                if similar in targets:
                    raise ValueError(f"{puzzle['puzzle_id']} uses a target as its own lure")


def _as_int(value):
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str) and value.strip().lstrip('-').isdigit():
        return int(value.strip())
    return None


def _csv_value(value):
    if value is None:
        return ''
    if isinstance(value, bool):
        return 'true' if value else 'false'
    return value


def _empty_board():
    return [[None for _ in range(GRID_SIZE)] for _ in range(GRID_SIZE)]


def _layout_cells(rng):
    """Move, rotate, and flip the same four-cell cluster onto the board."""
    cells = [(0, 0), (1, 0), (0, 1), (0, 2)]
    if rng.randrange(2):
        cells = [(-col, row) for col, row in cells]
    for _ in range(rng.randrange(4)):
        cells = [(-row, col) for col, row in cells]
    min_col = min(col for col, _row in cells)
    min_row = min(row for _col, row in cells)
    cells = [(col - min_col, row - min_row) for col, row in cells]
    max_col = max(col for col, _row in cells)
    max_row = max(row for _col, row in cells)
    shift_col = rng.randint(0, GRID_SIZE - 1 - max_col)
    shift_row = rng.randint(0, GRID_SIZE - 1 - max_row)
    return [(col + shift_col, row + shift_row) for col, row in cells]


def _shuffle_puzzle(puzzle, rng):
    """New positions and step order. High-confusion twins may swap target and lure."""
    puzzle = deepcopy(puzzle)
    steps = list(puzzle['steps'])
    rng.shuffle(steps)
    shuffled = []
    for step, (col, row) in zip(steps, _layout_cells(rng)):
        piece = step['piece']
        similar = list(step.get('similar_pieces') or [])
        if len(similar) == 1 and rng.randrange(2):
            piece, similar = similar[0], [piece]
        updated = dict(step)
        updated['piece'] = piece
        updated['col'] = col
        updated['row'] = row
        updated['similar_pieces'] = similar
        shuffled.append(updated)
    puzzle['steps'] = shuffled
    return puzzle


class EEGProtocol:
    def __init__(self, pair_id, run_id, room_id, lsl_mode='simulate',
                 puzzles_path=None, schedule_path=None, log_dir=None, order=None):
        document, schedule, puzzles = load_materials(puzzles_path, schedule_path, order)
        self.pair_id = str(pair_id)
        self.run_id = str(run_id)
        self.room_id = str(room_id)
        self.document = document
        self.schedule = schedule
        self.puzzles = puzzles
        self.catalog = {puzzle['puzzle_id']: puzzle for puzzle in document['puzzles']}
        self.puzzle_version = document['puzzle_version']
        self.order = [puzzle['puzzle_id'] for puzzle in puzzles]
        self.log_dir = Path(log_dir or (HERE.parent / 'logs' / 'eeg' / self.run_id))
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.events_path = self.log_dir / 'events.csv'
        self.steps_path = self.log_dir / 'steps.csv'
        self.manifest_path = self.log_dir / 'manifest.json'
        self.markers = MarkerSink(lsl_mode, self.log_dir / 'markers.jsonl')

        self.phase = 'ready'  # ready, active, between, done
        self.cursor = 0
        self.trial = None
        self.trials = []
        self.board = _empty_board()
        self.placements = {}
        self.by_cell = {}
        self.by_piece = {}
        self._event_seq = 0
        self._placement_seq = 0
        self._ops = {}
        self._lock = threading.Lock()
        self._write_events_header()
        self._write_steps()
        self._write_manifest()

    def start_trial(self, role, puzzle_id=None, shuffle=False):
        return self._run(self._start_trial, role, puzzle_id, bool(shuffle))

    def preselect(self, piece_idx, role, step_index=None, client_op_id=None,
                  client_time_ms=None, client_perf_ms=None):
        return self._run(
            self._preselect, role, piece_idx, step_index, client_op_id,
            client_time_ms, client_perf_ms)

    def submit(self, piece_idx, col, row, role='worker', step_index=None, client_op_id=None,
               client_time_ms=None, client_perf_ms=None):
        return self._run(
            self._submit, role, piece_idx, col, row, step_index, client_op_id,
            client_time_ms, client_perf_ms)

    def move(self, from_col, from_row, to_col, to_row, role='worker', step_index=None,
             client_op_id=None, client_time_ms=None, client_perf_ms=None):
        return self._run(
            self._move, role, from_col, from_row, to_col, to_row, step_index,
            client_op_id, client_time_ms, client_perf_ms)

    def remove(self, col, row, role='worker', step_index=None, client_op_id=None,
               client_time_ms=None, client_perf_ms=None):
        return self._run(
            self._remove, role, col, row, step_index, client_op_id,
            client_time_ms, client_perf_ms)

    def advance_step(self, role, step_index=None, client_op_id=None,
                     client_time_ms=None, client_perf_ms=None):
        return self._run(
            self._advance, role, step_index, client_op_id, client_time_ms, client_perf_ms)

    def target_rendered(self, role, step_index=None, client_op_id=None,
                        client_time_ms=None, client_perf_ms=None):
        return self._run(
            self._target_rendered, role, step_index, client_op_id,
            client_time_ms, client_perf_ms)

    def snapshot(self, role):
        with self._lock:
            return self._snapshot(role)

    def _run(self, method, role, *args):
        received = time.time()
        with self._lock:
            result = method(role, *args, received=received)
            if result.get('ok'):
                result['worker'] = self._snapshot('worker')
                result['helper'] = self._snapshot('helper')
            return result

    def _fail(self, message):
        return {'ok': False, 'message': message, 'duplicate': False}

    def _ok(self, message, duplicate=False):
        return {'ok': True, 'message': message, 'duplicate': duplicate}

    def _remember(self, client_op_id, result):
        if client_op_id:
            self._ops[client_op_id] = {'ok': True, 'message': result['message'], 'duplicate': True}
        return result

    def _replay(self, client_op_id):
        if client_op_id and client_op_id in self._ops:
            return dict(self._ops[client_op_id])
        return None

    def _require_worker(self, role):
        if role != 'worker':
            return self._fail('只有执行者可以操作')
        return None

    def _require_helper(self, role):
        if role != 'helper':
            return self._fail('只有指导者可以推进')
        return None

    def _current_step(self):
        if self.trial is None or self.phase != 'active':
            return None
        return self.trial['steps'][self.trial['active_step']]

    def _check_step(self, step_index):
        step = self._current_step()
        if step is None:
            return self._fail('请先开始题目')
        if step_index is not None and _as_int(step_index) != step['step_index']:
            return self._fail('步骤已过期')
        return None

    def _start_trial(self, role, puzzle_id=None, shuffle=False, received=None):
        denied = self._require_helper(role)
        if denied:
            return denied
        if self.phase == 'active':
            return self._fail('本题尚未结束')
        chosen = bool(puzzle_id)
        if chosen:
            puzzle = self.catalog.get(str(puzzle_id))
            if puzzle is None:
                return self._fail('没有这个条件')
            puzzle = deepcopy(puzzle)
            trial_index = len(self.trials) + 1
        else:
            if self.phase == 'done' or self.cursor >= len(self.puzzles):
                return self._fail('题目已全部完成')
            puzzle = self.puzzles[self.cursor]
            self.cursor += 1
            trial_index = self.cursor
        piece_order = list(range(NUM_PIECES))
        if shuffle:
            rng = random.Random()
            puzzle = _shuffle_puzzle(puzzle, rng)
            rng.shuffle(piece_order)
        steps = []
        for index, source in enumerate(puzzle['steps'], start=1):
            steps.append({
                'step_index': index,
                'target_piece': source['piece'],
                'target_col': source['col'],
                'target_row': source['row'],
                'first_preselect': None,
                'current_preselect': None,
                'reselect_count': 0,
                'first_submit': None,
                'correction_count': 0,
                'closed': False,
                'missing_preselect': None,
                'missing_submit': None,
            })
        self.trial = {
            'trial_index': trial_index,
            'puzzle': puzzle,
            'steps': steps,
            'active_step': 0,
            'open': True,
            'chosen': chosen,
            'piece_order': piece_order,
        }
        self.trials.append(self.trial)
        self.phase = 'active'
        self.board = _empty_board()
        self.by_cell = {}
        self.by_piece = {}
        self._event('trial_start', 'system', received=received)
        self._event(
            'target_presented', 'system', received=received,
            piece=steps[0]['target_piece'], col=steps[0]['target_col'], row=steps[0]['target_row'])
        self._persist()
        return self._ok('本题已开始')

    def _preselect(self, role, piece_idx, step_index, client_op_id,
                   client_time_ms, client_perf_ms, received=None):
        replay = self._replay(client_op_id)
        if replay:
            return replay
        denied = self._require_worker(role)
        if denied:
            return denied
        stale = self._check_step(step_index)
        if stale:
            return stale
        piece = _as_int(piece_idx)
        if piece is None or not (0 <= piece < NUM_PIECES):
            return self._fail('无效图块')
        step = self._current_step()
        if piece == step['current_preselect']:
            return self._remember(client_op_id, self._ok('仍是当前预选'))
        if step['first_preselect'] is None:
            step['first_preselect'] = piece
            event_type = 'first_preselect'
            message = '已记录首次预选'
        else:
            step['reselect_count'] += 1
            event_type = 'reselect'
            message = '已记录改选'
        step['current_preselect'] = piece
        self._event(
            event_type, 'worker', received=received, piece=piece,
            client_time_ms=client_time_ms, client_perf_ms=client_perf_ms,
            client_op_id=client_op_id)
        self._persist()
        return self._remember(client_op_id, self._ok(message))

    def _submit(self, role, piece_idx, col, row, step_index, client_op_id,
                client_time_ms, client_perf_ms, received=None):
        replay = self._replay(client_op_id)
        if replay:
            return replay
        denied = self._require_worker(role)
        if denied:
            return denied
        stale = self._check_step(step_index)
        if stale:
            return stale
        piece = _as_int(piece_idx)
        cell = self._cell(col, row)
        if piece is None or not (0 <= piece < NUM_PIECES):
            return self._fail('无效图块')
        if cell is None:
            return self._fail('坐标越界')
        col, row = cell
        if piece in self.by_piece:
            return self._fail('这块已经放过了')
        if self.by_cell.get((col, row)):
            return self._fail('这个格子已经有图块')
        placement = self._new_placement(piece, col, row)
        self.board[row][col] = piece
        step = self._current_step()
        if step['first_submit'] is None:
            step['first_submit'] = {
                'piece': piece, 'col': col, 'row': row, 'placement_id': placement['placement_id'],
            }
        self._event(
            'submit', 'worker', received=received, piece=piece, col=col, row=row,
            placement_id=placement['placement_id'], client_time_ms=client_time_ms,
            client_perf_ms=client_perf_ms, client_op_id=client_op_id)
        if self._placement_matches_step(step, piece, col, row):
            self._continue_after_answer(received)
        self._persist()
        return self._remember(client_op_id, self._ok('已放下'))

    def _move(self, role, from_col, from_row, to_col, to_row, step_index, client_op_id,
              client_time_ms, client_perf_ms, received=None):
        replay = self._replay(client_op_id)
        if replay:
            return replay
        denied = self._require_worker(role)
        if denied:
            return denied
        stale = self._check_step(step_index)
        if stale:
            return stale
        return self._fail('放下以后不能再移动')

    def _move_placement(self, placement_id, col, row, client_op_id,
                        client_time_ms, client_perf_ms, received):
        placement = self.placements[placement_id]
        if placement['removed']:
            return self._fail('该落子已经不在棋盘上')
        if placement['col'] == col and placement['row'] == row:
            return self._remember(client_op_id, self._ok('图块已在该格'))
        self._clear_destination(
            col, row, client_op_id, client_time_ms, client_perf_ms, received,
            keep=placement_id)
        self.board[placement['row']][placement['col']] = None
        self.by_cell.pop((placement['col'], placement['row']), None)
        placement['col'] = col
        placement['row'] = row
        self.board[row][col] = placement['piece']
        self.by_cell[(col, row)] = placement_id
        self._event(
            'correction_move', 'worker', received=received, piece=placement['piece'],
            col=col, row=row, placement_id=placement_id,
            affected_placement_id=placement_id, affected_step_index=placement['origin_step'],
            client_time_ms=client_time_ms, client_perf_ms=client_perf_ms, client_op_id=client_op_id)
        self._count_correction(placement)
        self._persist()
        return self._remember(client_op_id, self._ok('已移动'))

    def _remove(self, role, col, row, step_index, client_op_id,
                client_time_ms, client_perf_ms, received=None):
        replay = self._replay(client_op_id)
        if replay:
            return replay
        denied = self._require_worker(role)
        if denied:
            return denied
        stale = self._check_step(step_index)
        if stale:
            return stale
        cell = self._cell(col, row)
        if cell is None:
            return self._fail('坐标越界')
        placement_id = self.by_cell.get(cell)
        if placement_id is None:
            return self._fail('该格没有已提交的图块')
        placement = self.placements[placement_id]
        step = self._current_step()
        same_step = placement['trial_index'] == self.trial['trial_index'] and placement['origin_step'] == step['step_index']
        if not same_step:
            return self._fail('已经进入下一步的图块不能拿回')
        self._unlink(placement)
        self._event(
            'correction_remove', 'worker', received=received, piece=placement['piece'],
            col=placement['col'], row=placement['row'], placement_id=placement_id,
            affected_placement_id=placement_id, affected_step_index=placement['origin_step'],
            client_time_ms=client_time_ms, client_perf_ms=client_perf_ms, client_op_id=client_op_id)
        self._count_correction(placement)
        self._persist()
        return self._remember(client_op_id, self._ok('已拿回'))

    def _advance(self, role, step_index=None, client_op_id=None, client_time_ms=None,
                 client_perf_ms=None, received=None):
        replay = self._replay(client_op_id)
        if replay:
            return replay
        denied = self._require_helper(role)
        if denied:
            return denied
        stale = self._check_step(step_index)
        if stale:
            return stale
        self._continue_after_answer(
            received, client_time_ms, client_perf_ms, client_op_id, role='helper')
        self._persist()
        ended = self.phase != 'active'
        return self._remember(client_op_id, self._ok('本题已结束' if ended else '已进入下一步'))

    def _target_rendered(self, role, step_index, client_op_id, client_time_ms,
                         client_perf_ms, received=None):
        replay = self._replay(client_op_id)
        if replay:
            return replay
        denied = self._require_helper(role)
        if denied:
            denied['message'] = '只有指导者可以回报绘制'
            return denied
        stale = self._check_step(step_index)
        if stale:
            return stale
        step = self._current_step()
        self._event(
            'target_rendered', 'helper', received=received, piece=step['target_piece'],
            col=step['target_col'], row=step['target_row'],
            client_time_ms=client_time_ms, client_perf_ms=client_perf_ms, client_op_id=client_op_id)
        self._persist()
        return self._remember(client_op_id, self._ok('已记录绘制'))

    def _close_step(self, step, received, client_time_ms=None, client_perf_ms=None,
                    client_op_id=None, role='helper'):
        if step['closed']:
            return
        step['closed'] = True
        step['missing_preselect'] = step['first_preselect'] is None
        step['missing_submit'] = step['first_submit'] is None
        step['current_preselect'] = None
        self._event(
            'step_end', role, received=received,
            client_time_ms=client_time_ms, client_perf_ms=client_perf_ms, client_op_id=client_op_id)

    def _continue_after_answer(self, received, client_time_ms=None, client_perf_ms=None,
                               client_op_id=None, role='system'):
        step = self._current_step()
        self._close_step(
            step, received, client_time_ms, client_perf_ms, client_op_id, role=role)
        last = self.trial['active_step'] >= len(self.trial['steps']) - 1
        if not last:
            self.trial['active_step'] += 1
            opened = self._current_step()
            self._event(
                'target_presented', 'system', received=received,
                piece=opened['target_piece'], col=opened['target_col'], row=opened['target_row'])
            return
        self.trial['open'] = False
        self._event('trial_end', 'system', received=received)
        finished_schedule = not self.trial.get('chosen') and self.cursor >= len(self.puzzles)
        self.phase = 'done' if finished_schedule else 'between'

    def _clear_destination(self, col, row, client_op_id, client_time_ms, client_perf_ms,
                           received, keep=None):
        placement_id = self.by_cell.get((col, row))
        if placement_id is None or placement_id == keep:
            return
        placement = self.placements[placement_id]
        self._unlink(placement)
        self._event(
            'correction_replace', 'worker', received=received, piece=placement['piece'],
            col=col, row=row, placement_id=placement_id,
            affected_placement_id=placement_id, affected_step_index=placement['origin_step'],
            client_time_ms=client_time_ms, client_perf_ms=client_perf_ms, client_op_id=client_op_id)
        self._count_correction(placement)

    def _unlink(self, placement):
        placement['removed'] = True
        self.by_piece.pop(placement['piece'], None)
        self.by_cell.pop((placement['col'], placement['row']), None)
        if self.board[placement['row']][placement['col']] == placement['piece']:
            self.board[placement['row']][placement['col']] = None

    def _count_correction(self, placement):
        trial = self.trials[placement['trial_index'] - 1]
        trial['steps'][placement['origin_step'] - 1]['correction_count'] += 1

    def _new_placement(self, piece, col, row):
        self._placement_seq += 1
        placement_id = f"p{self._placement_seq:06d}"
        step = self._current_step()
        placement = {
            'placement_id': placement_id,
            'trial_index': self.trial['trial_index'],
            'origin_step': step['step_index'],
            'piece': piece,
            'col': col,
            'row': row,
            'removed': False,
        }
        self.placements[placement_id] = placement
        self.by_piece[piece] = placement_id
        self.by_cell[(col, row)] = placement_id
        return placement

    def _current_attempt(self):
        step = self._current_step()
        if step is None:
            return None
        for placement in self.placements.values():
            if placement['removed']:
                continue
            if placement['trial_index'] != self.trial['trial_index']:
                continue
            if placement['origin_step'] != step['step_index']:
                continue
            return placement
        return None

    def _placement_matches_step(self, step, piece, col, row):
        return (
            piece == step['target_piece']
            and col == step['target_col']
            and row == step['target_row']
        )

    def _cell(self, col, row):
        col = _as_int(col)
        row = _as_int(row)
        if col is None or row is None or not (0 <= col < GRID_SIZE and 0 <= row < GRID_SIZE):
            return None
        return col, row

    def _event(self, event_type, role, received=None, piece=None, col=None, row=None,
               placement_id=None, affected_placement_id=None, affected_step_index=None,
               client_time_ms=None, client_perf_ms=None, client_op_id=None):
        self._event_seq += 1
        event_id = f"e{self._event_seq:06d}"
        puzzle = self.trial['puzzle'] if self.trial else None
        step = None
        if self.trial and self.trial['open']:
            step = self.trial['steps'][self.trial['active_step']]
        elif self.trial:
            step = self.trial['steps'][-1]
        trial_index = self.trial['trial_index'] if self.trial else None
        step_index = step['step_index'] if step and event_type != 'trial_start' else None
        if event_type == 'trial_end':
            step_index = None
        lsl_status, lsl_meaning = self.markers.push(event_id, event_type, trial_index or '', step_index or '')
        received = received if received is not None else time.time()
        row_out = {
            'event_id': event_id,
            'pair_id': self.pair_id,
            'run_id': self.run_id,
            'room_id': self.room_id,
            'trial_index': trial_index,
            'puzzle_id': puzzle['puzzle_id'] if puzzle else None,
            'step_index': step_index,
            'role': role,
            'event_type': event_type,
            'condition_view': puzzle['condition_view'] if puzzle else None,
            'condition_confusion': puzzle['condition_confusion'] if puzzle else None,
            'client_time_ms': client_time_ms,
            'client_perf_ms': client_perf_ms,
            'client_clock': 'browser_date' if client_time_ms is not None else None,
            'server_time_unix': f"{received:.6f}",
            'server_time_iso': datetime.fromtimestamp(received).isoformat(timespec='milliseconds'),
            'server_clock': 'server_local',
            'piece_idx': piece,
            'piece_pattern': pattern_name(piece) if piece is not None else None,
            'col': col,
            'row': row,
            'col_1based': None if col is None else col + 1,
            'row_1based': None if row is None else row + 1,
            'placement_id': placement_id,
            'affected_placement_id': affected_placement_id,
            'affected_step_index': affected_step_index,
            'client_op_id': client_op_id,
            'puzzle_version': self.puzzle_version,
            'lsl_status': lsl_status,
            'lsl_time_meaning': lsl_meaning,
        }
        with self.events_path.open('a', encoding='utf-8', newline='') as handle:
            writer = csv.DictWriter(handle, fieldnames=EVENT_FIELDS)
            writer.writerow({key: _csv_value(row_out.get(key)) for key in EVENT_FIELDS})

    def _step_row(self, trial, step):
        puzzle = trial['puzzle']
        first = step['first_submit']
        final_piece = final_col = final_row = None
        if first is not None:
            placement = self.placements.get(first['placement_id'])
            if placement is not None and not placement['removed']:
                final_piece = placement['piece']
                final_col = placement['col']
                final_row = placement['row']
        preselect = step['first_preselect']
        if preselect is None:
            preselect_match = None
        else:
            preselect_match = preselect == step['target_piece']
        if first is None:
            piece_ok = position_ok = None
        else:
            piece_ok = first['piece'] == step['target_piece']
            position_ok = first['col'] == step['target_col'] and first['row'] == step['target_row']
        return {
            'pair_id': self.pair_id,
            'run_id': self.run_id,
            'room_id': self.room_id,
            'trial_index': trial['trial_index'],
            'puzzle_id': puzzle['puzzle_id'],
            'step_index': step['step_index'],
            'condition_view': puzzle['condition_view'],
            'condition_confusion': puzzle['condition_confusion'],
            'target_piece': step['target_piece'],
            'target_pattern': pattern_name(step['target_piece']),
            'target_col': step['target_col'],
            'target_row': step['target_row'],
            'target_col_1based': step['target_col'] + 1,
            'target_row_1based': step['target_row'] + 1,
            'first_preselect_piece': preselect,
            'first_submit_piece': None if first is None else first['piece'],
            'first_submit_col': None if first is None else first['col'],
            'first_submit_row': None if first is None else first['row'],
            'first_submit_col_1based': None if first is None else first['col'] + 1,
            'first_submit_row_1based': None if first is None else first['row'] + 1,
            'final_piece': final_piece,
            'final_col': final_col,
            'final_row': final_row,
            'final_col_1based': None if final_col is None else final_col + 1,
            'final_row_1based': None if final_row is None else final_row + 1,
            'reselect_count': step['reselect_count'],
            'correction_count': step['correction_count'],
            'first_preselect_matches_target': preselect_match,
            'submit_piece_correct': piece_ok,
            'submit_position_correct': position_ok,
            'missing_preselect': step['missing_preselect'],
            'missing_submit': step['missing_submit'],
            'puzzle_version': self.puzzle_version,
        }

    def _write_events_header(self):
        with self.events_path.open('w', encoding='utf-8', newline='') as handle:
            csv.DictWriter(handle, fieldnames=EVENT_FIELDS).writeheader()

    def _write_steps(self):
        with self.steps_path.open('w', encoding='utf-8', newline='') as handle:
            writer = csv.DictWriter(handle, fieldnames=STEP_FIELDS)
            writer.writeheader()
            for trial in self.trials:
                for step in trial['steps']:
                    writer.writerow({key: _csv_value(self._step_row(trial, step).get(key)) for key in STEP_FIELDS})

    def _write_manifest(self):
        payload = {
            'pair_id': self.pair_id,
            'run_id': self.run_id,
            'room_id': self.room_id,
            'puzzle_version': self.puzzle_version,
            'condition_order': self.order,
            'coordinate': self.document.get('coordinate'),
            'library': self.document.get('library'),
            'similarity_notes': self.document.get('similarity_notes'),
            'puzzles': self.puzzles,
            'clocks': {
                'client_time_ms': 'Browser Date.now at the gesture. Do not subtract it from server_time.',
                'client_perf_ms': 'Browser performance.now. Its origin is that page load, not the other computer.',
                'server_time': 'Server local clock when the event was accepted.',
                'lsl_time_meaning': 'server_emit is the server clock when the marker is pushed, not a calibrated client time.',
            },
            'final_piece_rule': 'final_* is the current cell of the first submission after later moves. If that placement was removed or replaced, final_* is empty and first_submit_* stays as first recorded.',
            'lsl': {
                'mode': self.markers.mode,
                'status': self.markers.status,
                'error': self.markers.error,
            },
        }
        self.manifest_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')

    def _persist(self):
        self._write_steps()
        self._write_manifest()

    def _target_area(self):
        area = _empty_board()
        if self.trial is None:
            return area
        for step in self.trial['steps']:
            area[step['target_row']][step['target_col']] = step['target_piece']
        return area

    def _button(self):
        if self.phase == 'ready':
            return 'start'
        if self.phase == 'active':
            return 'wait'
        if self.phase == 'between':
            return 'start_next'
        return 'done'

    def _snapshot(self, role):
        active = self.phase == 'active'
        step = self._current_step() if active else None
        trial_index = self.trial['trial_index'] if self.trial else None
        chosen = bool(self.trial and self.trial.get('chosen') and self.phase != 'ready')
        trial_total = None if chosen else len(self.puzzles)
        shared = bool(self.trial and self.trial['puzzle']['condition_view'] == 'shared')
        if role == 'worker':
            attempt = self._current_attempt()
            state = {
                'role': 'worker',
                'pair_id': self.pair_id,
                'run_id': self.run_id,
                'room_id': self.room_id,
                'trial_active': active,
                'trial_index': trial_index,
                'trial_total': trial_total,
                'step_index': None if step is None else step['step_index'],
                'step_total': None if self.trial is None else len(self.trial['steps']),
                'work_area': deepcopy(self.board),
                'piece_order': list(self.trial['piece_order']) if self.trial and self.phase != 'ready' else list(range(NUM_PIECES)),
                'current_preselect': None if step is None else step['current_preselect'],
                'current_attempt': None if attempt is None else {
                    'piece': attempt['piece'],
                    'col': attempt['col'],
                    'row': attempt['row'],
                },
                'status_text': self._worker_status(active, trial_index, step),
            }
            leaked = WORKER_FORBIDDEN.intersection(state)
            if leaked:
                raise RuntimeError(f'worker snapshot leaked {sorted(leaked)}')
            return state
        show_board = shared and self.trial is not None and self.phase != 'ready'
        puzzle = self.trial['puzzle'] if self.trial is not None and self.phase != 'ready' else None
        return {
            'role': 'helper',
            'pair_id': self.pair_id,
            'run_id': self.run_id,
            'room_id': self.room_id,
            'trial_active': active,
            'trial_index': trial_index if self.phase != 'ready' else None,
            'trial_total': None if self.phase == 'ready' else trial_total,
            'step_index': None if step is None else step['step_index'],
            'step_total': None if self.trial is None or self.phase == 'ready' else len(self.trial['steps']),
            'shared_view': shared if self.trial is not None and self.phase != 'ready' else None,
            'target_area': self._target_area() if self.trial is not None and self.phase != 'ready' else None,
            'highlight': None if step is None else {
                'piece': step['target_piece'],
                'pattern': pattern_name(step['target_piece']),
                'col': step['target_col'],
                'row': step['target_row'],
            },
            'work_area': deepcopy(self.board) if show_board else None,
            'button': self._button(),
            'factor_view': None if puzzle is None else puzzle['condition_view'],
            'factor_confusion': None if puzzle is None else puzzle['condition_confusion'],
            'factors_locked': self.phase == 'active',
            'status_text': self._helper_status(step),
        }

    def _worker_status(self, active, trial_index, step):
        if active and step is not None:
            label = f"第 {trial_index} 题" if self.trial.get('chosen') else f"第 {trial_index}/{len(self.puzzles)} 题"
            return f"{label}，第 {step['step_index']}/{len(self.trial['steps'])} 步。先点候选，再点空格。放错了点撤销。"
        if self.phase == 'between':
            return '本题已结束，等待指导者开始下一题。'
        if self.phase == 'done':
            return '全部题目已结束。'
        return '等待指导者开始本题。'

    def _helper_status(self, step):
        if self.phase == 'active' and step is not None:
            return '请口头描述金色高亮的图块。执行者放成和金色框一致后，才会进入下一块。'
        if self.phase == 'between':
            return '本题已结束。'
        if self.phase == 'done':
            return '全部题目已结束。'
        return '准备开始。请口头协作，程序不记录实际说了什么。'
