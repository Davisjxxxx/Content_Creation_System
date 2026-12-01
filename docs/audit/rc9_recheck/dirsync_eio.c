/* RC9 recheck fault shim: a committed SQLite transaction whose acknowledgement is lost.
 *
 * In DELETE journal mode with PRAGMA synchronous=EXTRA, SQLite commits by unlinking the
 * rollback journal and then fsyncs the containing directory (unixDelete, dirSync).  If that
 * directory fsync fails, SQLite returns SQLITE_IOERR_DIR_FSYNC although the journal is
 * already gone, i.e. the transaction is committed.  This shim reproduces exactly that, once:
 *
 *   astra_arm()  -> after the next successful unlink() of "admissions.sqlite3-journal",
 *                   the next fsync()/fdatasync() of a DIRECTORY descriptor performs the real
 *                   sync (so the commit is genuinely durable) and then reports EIO.
 *
 * Nothing else is altered.  Disarmed, every call passes straight through.
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

static volatile int armed = 0;
static volatile int unlinked = 0;
static volatile int fired = 0;
static const char *SUFFIX = "admissions.sqlite3-journal";

int astra_arm(void) { armed = 1; unlinked = 0; return 0; }
int astra_disarm(void) { armed = 0; unlinked = 0; return 0; }
int astra_fired(void) { return fired; }

static int ends_with(const char *s, const char *suffix) {
    size_t n = strlen(s), m = strlen(suffix);
    return n >= m && strcmp(s + n - m, suffix) == 0;
}

int unlink(const char *path) {
    static int (*real)(const char *) = NULL;
    if (!real) real = (int (*)(const char *))dlsym(RTLD_NEXT, "unlink");
    int rc = real(path);
    if (armed && rc == 0 && path && ends_with(path, SUFFIX)) {
        unlinked = 1;
        fprintf(stderr, "[dirsync_eio] journal unlinked (commit point passed): %s\n", path);
    }
    return rc;
}

static int fire_if_due(int fd, int (*real)(int)) {
    struct stat st;
    if (armed && unlinked && fstat(fd, &st) == 0 && S_ISDIR(st.st_mode)) {
        armed = 0;
        unlinked = 0;
        int rc = real(fd); /* the directory entry change is really made durable */
        fired++;
        fprintf(stderr, "[dirsync_eio] directory fsync after journal unlink: real rc=%d, reporting EIO\n", rc);
        errno = EIO;
        return 1;
    }
    return 0;
}

int fsync(int fd) {
    static int (*real)(int) = NULL;
    if (!real) real = (int (*)(int))dlsym(RTLD_NEXT, "fsync");
    if (fire_if_due(fd, real)) return -1;
    return real(fd);
}

int fdatasync(int fd) {
    static int (*real)(int) = NULL;
    if (!real) real = (int (*)(int))dlsym(RTLD_NEXT, "fdatasync");
    if (fire_if_due(fd, real)) return -1;
    return real(fd);
}
