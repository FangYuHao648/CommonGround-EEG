"""Process-wide EEG run configured by ``python run.py eeg``."""
import socket

from eeg.protocol import EEGProtocol


_protocol = None


def configure(pair_id, run_id, room_id, lsl_mode='simulate', puzzles_path=None,
              schedule_path=None, log_dir=None, order=None):
    global _protocol
    _protocol = EEGProtocol(
        pair_id=pair_id,
        run_id=run_id,
        room_id=room_id,
        lsl_mode=lsl_mode,
        puzzles_path=puzzles_path,
        schedule_path=schedule_path,
        log_dir=log_dir,
        order=order,
    )
    return _protocol


def clear():
    global _protocol
    _protocol = None


def get_protocol():
    return _protocol


def local_ipv4():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(('8.8.8.8', 80))
        return sock.getsockname()[0]
    except OSError:
        return '127.0.0.1'
    finally:
        sock.close()


def print_launch(protocol, port):
    ip = local_ipv4()
    query = f"session={protocol.room_id}&auto_worker=human&auto_helper=human"
    print(f"[eeg] pair={protocol.pair_id} run={protocol.run_id} version={protocol.puzzle_version}")
    print(f"[eeg] order={','.join(protocol.order)}")
    print(f"[eeg] logs={protocol.log_dir}")
    print(f"[eeg] lsl={protocol.markers.status}")
    print("[eeg] 指导者 A 与执行者 B 使用同一个房间号。请用两个独立的浏览器会话。")
    for label, page in (('指导者 A', 'helper'), ('执行者 B', 'worker')):
        print(f"[eeg] {label}:")
        print(f"  http://127.0.0.1:{port}/{page}?{query}")
        if ip not in ('127.0.0.1', '0.0.0.0'):
            print(f"  http://{ip}:{port}/{page}?{query}")
