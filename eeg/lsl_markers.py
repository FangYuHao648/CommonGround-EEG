"""Optional Lab Streaming Layer markers.

Marker timestamps are the server clock at ``push_sample`` (or the simulated
write). They are not the browser clock and are not subtracted from it.
"""
import json
from datetime import datetime
from pathlib import Path


class MarkerSink:
    def __init__(self, mode, path):
        self.mode = mode
        self.path = Path(path) if path else None
        self.outlet = None
        self.error = ''
        if mode == 'off':
            self.status = 'off'
        elif mode == 'simulate':
            self.status = 'simulated'
            if self.path:
                self.path.write_text('', encoding='utf-8')
        elif mode == 'auto':
            try:
                import pylsl
                info = pylsl.StreamInfo(
                    'CommonGroundEEG', 'Markers', 1, 0, 'string', 'commonground-eeg')
                self.outlet = pylsl.StreamOutlet(info)
                self.status = 'sent'
            except Exception as exc:
                self.outlet = None
                self.status = 'unavailable'
                self.error = str(exc)
        else:
            raise ValueError(f'Unknown LSL mode: {mode}')

    def push(self, event_id, event_type, trial_index, step_index):
        """Return ``(lsl_status, lsl_time_meaning)`` for this event."""
        sample = f"{event_id}|{event_type}|{trial_index}|{step_index if step_index is not None else ''}"
        if self.outlet is not None:
            self.outlet.push_sample([sample])
            return 'sent', 'server_emit'
        if self.status == 'simulated' and self.path is not None:
            record = {
                'event_id': event_id,
                'event_type': event_type,
                'trial_index': trial_index,
                'step_index': step_index,
                'server_emit_unix': datetime.now().timestamp(),
                'server_emit_iso': datetime.now().isoformat(timespec='milliseconds'),
                'time_meaning': 'server_emit',
                'sample': sample,
            }
            with self.path.open('a', encoding='utf-8') as handle:
                handle.write(json.dumps(record, ensure_ascii=False) + '\n')
            return 'simulated', 'server_emit'
        return 'unavailable' if self.mode != 'off' else 'off', ''
