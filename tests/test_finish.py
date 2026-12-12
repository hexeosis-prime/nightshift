"""finish.finish re-makes chunks made from an older cut (Dec 12: a re-run after the edit was tightened joined the old
picture to the new sound). python3 tests/test_finish.py"""
import os
import shutil
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from nightshift import finish as F


def clip(path, src, seconds):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"{src}=s=320x180:r=24:d={seconds}", "-f", "lavfi", "-i",
                    f"sine=d={seconds}", "-shortest", "-c:a", "aac", path], check=True)


def frames(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_frames", "-show_entries", "stream=nb_read_frames",
                        "-of", "csv=p=0", path], capture_output=True, text=True, check=True)
    return int(r.stdout.strip())


def main():
    d = tempfile.mkdtemp(prefix="ns_finish_")
    try:
        cut, out = os.path.join(d, "p_cut.mp4"), os.path.join(d, "p.mp4")
        clip(cut, "testsrc2", 4)
        made = []
        F.finish(cut, out, look="none", grain=0, chunk_s=2.0, on_event=made.append)
        assert len(made) == 2 and frames(out) == 96, (made, frames(out))
        made.clear()
        F.finish(cut, out, look="none", grain=0, chunk_s=2.0, on_event=made.append)
        assert made == [], made                                   # nothing changed: chunks kept
        time.sleep(1.1)
        clip(cut, "testsrc", 3)                                   # a new, shorter cut
        F.finish(cut, out, look="none", grain=0, chunk_s=2.0, on_event=made.append)
        assert len(made) == 2 and frames(out) == 72, (made, frames(out))
    finally:
        shutil.rmtree(d, ignore_errors=True)
    print("finish ok")


if __name__ == "__main__":
    main()
