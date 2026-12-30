"""Session protocol with a synthetic packed buffer, no devices or services."""
import contextlib
import io
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile
import unittest

CAMERA = Path(__file__).resolve().parents[1] / "camera"
CONTROL = runpy.run_path(str(CAMERA / "android-camera-session.py"))


def source():
    code = (CAMERA / "camera-frame.h").read_text()
    focus = (CAMERA / "camera-focus.h").read_text()
    profile = dict(s.split("=") for s in (CAMERA / "profile.sh").read_text().splitlines()
                   if s.startswith("session_"))
    preamble = "".join(f"#define {k.upper()} {v}\n" for k, v in profile.items())
    # Regular files in a private working directory stand in for the two mounts.
    text = preamble + r"""
#include <fcntl.h>
#include <stdio.h>
#include <unistd.h>
#include <time.h>
#include <stdatomic.h>
#include <assert.h>
#include <sys/wait.h>
#include "camera-image.h"
#define require(cond, msg) assert(cond)
#define check_stop() ((void)0)
#define phase(name) ((void)0)
static struct { atomic_bool failed; int frame, ae, af, buffer;
long long exposure, duration, timestamp; int iso, awb, noise, edge, compensation, has_compensation;
} shot, *current=&shot;
static void (*on_error)(void);
"""
    text += focus[focus.index("static char result_row"):focus.index("static bool read_states")]
    text += code[code.index("static void write_all"):code.index('#include "camera-session.h"')]
    text += (CAMERA / "camera-session.h").read_text()
    text += r"""
#define READ_OFTEN 3
#define window local_window
struct camera_size { struct image_size yuv; const char *facing; int orientation, burst; };
static unsigned char y[FULL_WIDTH*FULL_HEIGHT], uv[sizeof(y)/4];
static int lock(int buf, int mode, int fd, void *rect, struct planes *p) {
    (void)buf; (void)mode; (void)fd; (void)rect;
    *p=(struct planes){3,{{y,1,FULL_WIDTH},{uv,1,FULL_WIDTH/2},{uv,1,FULL_WIDTH/2}}};
    return 0;
}
static void release(int buf) {(void)buf;}
static int unlock(int buf, void *fd) {(void)buf; (void)fd; return 0;}
static struct { __typeof__(&lock) lock; __typeof__(&release) release;
                __typeof__(&unlock) unlock; } window={lock,release,unlock};
"""
    text += code[code.index("static struct image read_yuv"):code.index("static void save_output")]
    text += r"""
static void touch(const char *path) {
    int fd=open(path, O_WRONLY|O_CREAT|O_EXCL, 0600);
    assert(fd>=0 && close(fd)==0);
}
int main(int argc, char **argv) {
    (void)consider_yuv;
    for (size_t i=0;i<sizeof(y);++i) y[i]=(unsigned char)i;
    memset(uv, 128, sizeof(uv));
    int64_t until=session_clock()+SESSION_MAX_SECONDS*1000;
    if (argc>1 && !strcmp(argv[1],"expired"))
        return session_request(0,0);
    if (argc>1 && !strcmp(argv[1],"stop")) {
        touch("requests/stop");
        touch("requests/shot-01");
        return session_request(0,until);
    }
    pid_t pid=0;
    if (argc==1) {
        pid=fork();
        assert(pid>=0);
        if (!pid) {
            while (access("frame/ready", F_OK)) usleep(1000);
            for (int i=1;i<=4;++i) {
                char path[64];
                snprintf(path,sizeof(path),"requests/shot-%02d",i);
                int64_t start=session_clock();
                touch(path);
                snprintf(path,sizeof(path),"frame/result-%02d",i);
                while (access(path,F_OK)) usleep(1000);
                fprintf(stderr,"warm %d %lld ms\n",i,(long long)(session_clock()-start));
            }
            touch("requests/stop");
            return 0;
        }
    }
    int i=0;
    while (i<SESSION_MAX_SHOTS) {
        int count=session_request(i,until);
        if (!count) break;
        for (; count; --count, ++i) {
            shot.frame=6+i;
            current->timestamp=session_clock()*1000000;
            report_result();
            save_image((struct camera_size){{FULL_WIDTH,FULL_HEIGHT},"rear",90,SESSION_MAX_SHOTS},i);
            session_publish(i,result_row);
        }
    }
    if (pid) {
        int status;
        assert(waitpid(pid,&status,0)==pid && !status && i==4);
    }
    fprintf(stderr,"session complete count=%d\n",i);
}
"""
    return text.replace("/trial/", "")


class SessionTests(unittest.TestCase):
    def test_profile_is_single_full_still(self):
        for item, good in (({}, True), ({"TEMPLATE": "preview"}, False), ({"SIZE": "preview"}, False),
                           ({"BURST": "2"}, False), ({"FORMAT": "jpeg"}, True), ({"SESSION": "2"}, False)):
            options = {"SESSION": "1", "SIZE": "full", "TEMPLATE": "still", **item}
            env = {"SINOPIA_CAMERA_" + k: v for k, v in options.items()}
            run = subprocess.run(["sh", "-ec", 'repo=$1; . "$repo/camera/android-camera-host.sh"; '
                                  'camera_nodes camera-frame "" rear', "sh", CAMERA.parent],
                                 capture_output=True, env=env, timeout=5)
            self.assertEqual(run.returncode, 0 if good else 2)

    @unittest.skipUnless(shutil.which("cc"), "needs C compiler")
    def test_same_client_single_burst_single_and_shutdown(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            cmd = ["cc", "-O2", "-Wall", "-Wextra", "-Werror", "-I", CAMERA, "-x", "c", "-", "-o", root/"live"]
            subprocess.run(cmd, input=source(), text=True, timeout=15, check=True)
            out = root / "trial"
            out.mkdir()
            for mode in ("expired", "stop", "external"):
                tree = root / mode
                tree.mkdir()
                (tree / "frame").mkdir(mode=0o700)
                (tree / "requests").mkdir()
                (tree / "output").symlink_to("frame")
                (tree / "commands").symlink_to("requests")
                with subprocess.Popen([root / "live", mode], cwd=tree, stderr=subprocess.PIPE, text=True) as proc:
                    try:
                        if mode == "external":
                            with contextlib.redirect_stdout(io.StringIO()) as reply:
                                CONTROL["request"](tree, out, 8)
                                first, path, _ = CONTROL["request"](tree, out, 8, 2)
                                self.assertEqual((first, path.name), (2, "frame-02.i420"))
                                with self.assertRaises(ValueError):
                                    CONTROL["request"](tree, out, 8, 8)
                                CONTROL["request"](tree, out, 8)
                            self.assertTrue((tree/"requests/burst-02-2").exists())
                            self.assertIn("frame-04.i420", reply.getvalue())
                            self.assertIn("fps=", reply.getvalue())
                            (tree / "requests/stop").touch()
                        log = proc.communicate(timeout=5)[1]
                    finally:
                        if proc.poll() is None:
                            proc.kill()
                    self.assertEqual(proc.returncode, 0)
                    self.assertIn("session end " + ("deadline" if mode == "expired" else "stop"), log)
                    if mode != "external":
                        self.assertFalse(list((tree / "frame").glob("*.i420")))
                        continue
                    (tree / "clients").mkdir()
                    (tree / "selection").write_text("10/live/still/full/rear")
                    summary = tree / "clients/frame.log"
                    summary.write_text(log)
                    metrics = CONTROL["REPORT"]["frame_metrics"](summary, tree / "frame")
                    self.assertEqual(metrics.count("I420"), 4)
                    self.assertEqual(list(CONTROL["REPORT"]["capture_results"](log)),
                                     [s for s in reply.getvalue().splitlines() if s.startswith("frame=")])
