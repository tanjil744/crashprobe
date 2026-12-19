#define _GNU_SOURCE
#define _POSIX_C_SOURCE 200809L
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <pthread.h>
#include <semaphore.h>
#include <signal.h>
#include <stdatomic.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

/* Copyright (c) 2026 Md Tanjil Rahman. */
enum { MAX_JOBS = 64, PAYLOAD_BYTES = 32768 };
enum { CHECKPOINT = 1, EXIT_EVENT = 2, ACQUIRE = 1, RELEASE = 2 };
typedef struct { int kind, job, value; } Event;
typedef struct {
    int jobs, slots, victims, timeout_ms, poll_ms;
    const char *policy, *monitor, *fault, *dir, *report;
} Config;
typedef struct {
    pid_t pid;
    sem_t *gate;
    bool started, held, reaped;
    double killed_at;
} Job;
typedef struct {
    int out, count, poll_ms;
    bool polling;
    pid_t pids[MAX_JOBS];
    atomic_int checks, error;
    atomic_bool stop;
    sem_t consumed;
} Reaper;
typedef struct { int id; sem_t *gate; int out; const char *dir; int result; } Work;

static double now_ms(void) {
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t)) { perror("clock_gettime"); exit(1); }
    return t.tv_sec * 1000.0 + t.tv_nsec / 1000000.0;
}
static int write_all(int fd, const void *data, size_t size) {
    const unsigned char *p = data;
    while (size) {
        ssize_t n = write(fd, p, size);
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) return -1;
        p += n; size -= (size_t)n;
    }
    return 0;
}
static int read_all(int fd, void *data, size_t size) {
    unsigned char *p = data;
    while (size) {
        ssize_t n = read(fd, p, size);
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) return -1;
        p += n; size -= (size_t)n;
    }
    return 0;
}
static int send_event(int fd, Event event) {
    /* One atomic pipe write; Event is smaller than POSIX's minimum PIPE_BUF. */
    ssize_t n;
    do { n = write(fd, &event, sizeof event); } while (n < 0 && errno == EINTR);
    return n == (ssize_t)sizeof event ? 0 : -1;
}
static int checkpoint(Work *w, int phase) {
    if (send_event(w->out, (Event){CHECKPOINT, w->id, phase})) return -1;
    int result;
    do { result = sem_wait(w->gate); } while (result && errno == EINTR);
    return result;
}
static unsigned char expected_byte(int job, size_t index) {
    return (unsigned char)('A' + ((size_t)job * 7 + index) % 26);
}
static void *perform_work(void *arg) {
    Work *w = arg;
    w->result = 1;
    int ready;
    do { ready = sem_wait(w->gate); } while (ready && errno == EINTR);
    if (ready || checkpoint(w, ACQUIRE)) return NULL;
    char path[4096];
    int length = snprintf(path, sizeof path, "%s/job-%02d.bin", w->dir, w->id);
    if (length < 0 || (size_t)length >= sizeof path) return NULL;
    int fd = open(path, O_CREAT | O_TRUNC | O_RDWR, 0600);
    if (fd < 0) return NULL;
    unsigned char data[4096];
    bool ok = true;
    for (size_t offset = 0; offset < PAYLOAD_BYTES; offset += sizeof data) {
        for (size_t i = 0; i < sizeof data; ++i) data[i] = expected_byte(w->id, offset + i);
        if (write_all(fd, data, sizeof data)) { ok = false; break; }
    }
    if (ok && (fsync(fd) || lseek(fd, 0, SEEK_SET) < 0)) ok = false;
    for (size_t offset = 0; ok && offset < PAYLOAD_BYTES; offset += sizeof data) {
        if (read_all(fd, data, sizeof data)) { ok = false; break; }
        for (size_t i = 0; i < sizeof data; ++i) {
            if (data[i] != expected_byte(w->id, offset + i)) { ok = false; break; }
        }
    }
    if (close(fd)) ok = false;
    if (ok && !checkpoint(w, RELEASE)) w->result = 0;
    return NULL;
}
static int notify_exit(Reaper *r, int job) {
    if (atomic_load(&r->stop)) return 1;
    if (send_event(r->out, (Event){EXIT_EVENT, job, 0})) {
        atomic_store(&r->error, EIO); return -1;
    }
    int status;
    do { status = sem_wait(&r->consumed); } while (status && errno == EINTR);
    if (status) { atomic_store(&r->error, errno); return -1; }
    return atomic_load(&r->stop) ? 1 : 0;
}
static void *reap_children(void *arg) {
    Reaper *r = arg;
    bool seen[MAX_JOBS] = {false};
    int remaining = r->count;
    while (remaining) {
        if (!r->polling) {
            siginfo_t info = {0};
            atomic_fetch_add(&r->checks, 1);
            int result = waitid(P_ALL, 0, &info, WEXITED | WNOWAIT);
            if (result < 0 && errno == EINTR) continue;
            if (result < 0) { atomic_store(&r->error, errno); return NULL; }
            int job = -1;
            for (int i = 0; i < r->count; ++i) if (r->pids[i] == info.si_pid) job = i;
            if (job < 0) { atomic_store(&r->error, EIO); return NULL; }
            if (notify_exit(r, job)) return NULL;
            --remaining;
        } else {
            for (int i = 0; i < r->count; ++i) {
                if (seen[i]) continue;
                siginfo_t info = {0};
                atomic_fetch_add(&r->checks, 1);
                int result = waitid(P_PID, (id_t)r->pids[i], &info, WEXITED | WNOWAIT | WNOHANG);
                if (result < 0 && errno == EINTR) continue;
                if (result < 0) { atomic_store(&r->error, errno); return NULL; }
                if (info.si_pid > 0) {
                    seen[i] = true; --remaining;
                    if (notify_exit(r, i)) return NULL;
                }
            }
            if (remaining) {
                struct timespec delay = {r->poll_ms / 1000, (r->poll_ms % 1000) * 1000000L};
                while (nanosleep(&delay, &delay) && errno == EINTR) {}
            }
        }
    }
    return NULL;
}
static void trace(FILE *f, double start, const char *event, int job, pid_t pid) {
    fprintf(f, "{\"ms\":%.3f,\"event\":\"%s\",\"job\":%d,\"pid\":%ld}\n",
            now_ms() - start, event, job, (long)pid);
    fflush(f);
}
static void usage(FILE *f) {
    fprintf(f, "CrashProbe - Md Tanjil Rahman\n"
        "Usage: crashprobe [--policy naive|recover] [--monitor event|poll]\n"
        "  [--fault none|after-acquire|before-release] [--victims N]\n"
        "  [--jobs 1..64] [--slots N] [--timeout-ms N] [--poll-ms N]\n"
        "  --output-dir DIRECTORY --report FILE\n"
        "Exit codes: 0 checks passed, 2 experiment found a failure, 1 setup error.\n");
}
static bool number(const char *s, int *out) {
    char *end;
    errno = 0;
    long n = strtol(s, &end, 10);
    if (!*s || *end || errno || n < 0 || n > 600000) return false;
    *out = (int)n; return true;
}
static int parse(int argc, char **argv, Config *c) {
    for (int i = 1; i < argc; ++i) {
        const char *key = argv[i];
        if (!strcmp(key, "--help")) { usage(stdout); exit(0); }
        if (i + 1 >= argc) return -1;
        const char *v = argv[++i];
        if (!strcmp(key, "--policy")) c->policy = v;
        else if (!strcmp(key, "--monitor")) c->monitor = v;
        else if (!strcmp(key, "--fault")) c->fault = v;
        else if (!strcmp(key, "--output-dir")) c->dir = v;
        else if (!strcmp(key, "--report")) c->report = v;
        else {
            int *target = NULL;
            if (!strcmp(key, "--jobs")) target = &c->jobs;
            else if (!strcmp(key, "--slots")) target = &c->slots;
            else if (!strcmp(key, "--victims")) target = &c->victims;
            else if (!strcmp(key, "--timeout-ms")) target = &c->timeout_ms;
            else if (!strcmp(key, "--poll-ms")) target = &c->poll_ms;
            if (!target || !number(v, target)) return -1;
        }
    }
    if (strcmp(c->policy, "naive") && strcmp(c->policy, "recover")) return -1;
    if (strcmp(c->monitor, "event") && strcmp(c->monitor, "poll")) return -1;
    if (strcmp(c->fault, "none") && strcmp(c->fault, "after-acquire") && strcmp(c->fault, "before-release")) return -1;
    if (!strcmp(c->fault, "none")) c->victims = 0;
    if (!c->dir || !c->report || c->jobs < 1 || c->jobs > MAX_JOBS || c->slots < 1 ||
        c->slots > c->jobs || c->victims > c->jobs || c->timeout_ms < 50 || c->poll_ms < 1) return -1;
    return 0;
}
int main(int argc, char **argv) {
    Config c = {6, 2, 2, 2000, 50, "recover", "event", "after-acquire", NULL, NULL};
    if (parse(argc, argv, &c)) { usage(stderr); return 1; }
    if (mkdir(c.dir, 0700) && errno != EEXIST) { perror("output directory"); return 1; }
    char trace_path[4096];
    int len = snprintf(trace_path, sizeof trace_path, "%s/trace.jsonl", c.dir);
    if (len < 0 || (size_t)len >= sizeof trace_path) return 1;
    FILE *tf = fopen(trace_path, "w");
    if (!tf) { perror("trace"); return 1; }
    /* A dead peer becomes an error return rather than killing the supervisor. */
    struct sigaction ignore = {0}; ignore.sa_handler = SIG_IGN;
    sigemptyset(&ignore.sa_mask);
    if (sigaction(SIGPIPE, &ignore, NULL)) { perror("sigaction"); fclose(tf); return 1; }
    int events[2];
    if (pipe(events)) { perror("pipe"); fclose(tf); return 1; }
    sem_t *gates = mmap(NULL, sizeof(sem_t) * (size_t)c.jobs, PROT_READ | PROT_WRITE,
                        MAP_SHARED | MAP_ANONYMOUS, -1, 0);
    if (gates == MAP_FAILED) { perror("mmap"); fclose(tf); return 1; }
    for (int i = 0; i < c.jobs; ++i) {
        if (sem_init(&gates[i], 1, 0)) { perror("gate semaphore"); fclose(tf); return 1; }
    }
    Job jobs[MAX_JOBS] = {0};
    double start = now_ms();
    fflush(NULL);
    for (int i = 0; i < c.jobs; ++i) {
        pid_t pid = fork();
        if (pid < 0) {
            perror("fork");
            for (int j = 0; j < i; ++j) kill(jobs[j].pid, SIGKILL);
            for (int j = 0; j < i; ++j) waitpid(jobs[j].pid, NULL, 0);
            fclose(tf); return 1;
        }
        if (pid == 0) {
            close(events[0]);
            fclose(tf);
            Work work = {i, &gates[i], events[1], c.dir, 1};
            pthread_t worker;
            if (pthread_create(&worker, NULL, perform_work, &work)) _exit(71);
            if (pthread_join(worker, NULL)) _exit(72);
            close(work.out);
            _exit(work.result ? 74 : 0);
        }
        jobs[i].pid = pid; jobs[i].gate = &gates[i];
        trace(tf, start, "created", i, pid);
    }
    sem_t slots;
    if (sem_init(&slots, 0, (unsigned)c.slots)) {
        perror("sem_init");
        for (int i = 0; i < c.jobs; ++i) kill(jobs[i].pid, SIGKILL);
        for (int i = 0; i < c.jobs; ++i) waitpid(jobs[i].pid, NULL, 0);
        fclose(tf); return 1;
    }
    Reaper reaper = {.out = events[1], .count = c.jobs, .poll_ms = c.poll_ms,
                     .polling = !strcmp(c.monitor, "poll")};
    atomic_init(&reaper.checks, 0); atomic_init(&reaper.error, 0);
    atomic_init(&reaper.stop, false);
    if (sem_init(&reaper.consumed, 0, 0)) {
        perror("reaper semaphore");
        for (int i = 0; i < c.jobs; ++i) kill(jobs[i].pid, SIGKILL);
        for (int i = 0; i < c.jobs; ++i) waitpid(jobs[i].pid, NULL, 0);
        fclose(tf); sem_destroy(&slots); return 1;
    }
    for (int i = 0; i < c.jobs; ++i) reaper.pids[i] = jobs[i].pid;
    pthread_t watcher;
    if (pthread_create(&watcher, NULL, reap_children, &reaper)) {
        for (int i = 0; i < c.jobs; ++i) kill(jobs[i].pid, SIGKILL);
        for (int i = 0; i < c.jobs; ++i) waitpid(jobs[i].pid, NULL, 0);
        fclose(tf); sem_destroy(&slots); return 1;
    }
    int remaining = c.jobs, completed = 0, injected = 0, reclaimed = 0;
    int leaked = 0, cancelled = 0, unexpected = 0, active = 0, max_active = 0;
    bool timeout = false, stalled = false, internal_error = false;
    double recovery_total = 0, recovery_max = 0;
    while (remaining) {
        if (!timeout && !stalled) {
            for (int i = 0; i < c.jobs; ++i) {
                if (jobs[i].started || jobs[i].reaped) continue;
                if (sem_trywait(&slots)) {
                    if (errno != EAGAIN && errno != EINTR) internal_error = true;
                    break;
                }
                /* Sole-owner ledger: only this supervisor thread grants/releases. */
                jobs[i].held = true; jobs[i].started = true; ++active;
                if (active > max_active) max_active = active;
                trace(tf, start, "granted", i, jobs[i].pid);
                if (sem_post(jobs[i].gate)) kill(jobs[i].pid, SIGKILL);
            }
        }
        /* A proven empty pool is different from a slow machine hitting a deadline. */
        if (!timeout && !stalled && active == 0 && remaining > 0) {
            int count;
            if (sem_getvalue(&slots, &count)) internal_error = true;
            else if (count == 0) {
                stalled = true;
                trace(tf, start, "resource-stalled", -1, 0);
                for (int i = 0; i < c.jobs; ++i) if (!jobs[i].reaped) kill(jobs[i].pid, SIGKILL);
            }
        }
        if (!timeout && !stalled && (now_ms() - start >= c.timeout_ms || internal_error)) {
            timeout = true;
            trace(tf, start, "deadline", -1, 0);
            for (int i = 0; i < c.jobs; ++i) if (!jobs[i].reaped) kill(jobs[i].pid, SIGKILL);
        }
        struct pollfd pfd = {events[0], POLLIN, 0};
        int ready = poll(&pfd, 1, 10);
        if (ready < 0 && errno == EINTR) continue;
        if (ready < 0) { internal_error = true; continue; }
        if (!ready) {
            if (atomic_load(&reaper.error)) { internal_error = true; break; }
            continue;
        }
        Event event;
        if (read_all(events[0], &event, sizeof event)) { internal_error = true; break; }
        if (event.job < 0 || event.job >= c.jobs) { internal_error = true; break; }
        Job *job = &jobs[event.job];
        if (event.kind == CHECKPOINT) {
            const char *phase = event.value == ACQUIRE ? "after-acquire" : "before-release";
            trace(tf, start, phase, event.job, job->pid);
            if (!timeout && !stalled && event.job < c.victims && !strcmp(c.fault, phase)) {
                if (kill(job->pid, SIGKILL)) { internal_error = true; continue; }
                job->killed_at = now_ms(); ++injected;
                trace(tf, start, "fault-injected", event.job, job->pid);
            } else if (!timeout && !stalled && sem_post(job->gate)) {
                kill(job->pid, SIGKILL);
            }
        } else if (event.kind == EXIT_EVENT) {
            if (job->reaped) { internal_error = true; continue; }
            /* Keep each dead child unreaped until this sole-owner thread handles it.
             * Its PID cannot be reused while a cancellation decision is pending. */
            int status;
            pid_t waited;
            do { waited = waitpid(job->pid, &status, 0); } while (waited < 0 && errno == EINTR);
            if (waited != job->pid) { internal_error = true; break; }
            job->reaped = true; --remaining;
            bool success = WIFEXITED(status) && WEXITSTATUS(status) == 0;
            if (success) ++completed;
            else if ((timeout || stalled) && job->killed_at == 0) ++cancelled;
            else if (job->killed_at == 0) ++unexpected;
            trace(tf, start, success ? "completed" : "terminated", event.job, job->pid);
            if (job->held) {
                job->held = false; --active;
                if (success || !strcmp(c.policy, "recover")) {
                    if (sem_post(&slots)) internal_error = true;
                    if (!success) {
                        ++reclaimed;
                        if (job->killed_at > 0) {
                            double latency = now_ms() - job->killed_at;
                            recovery_total += latency;
                            if (latency > recovery_max) recovery_max = latency;
                        }
                        trace(tf, start, "reclaimed", event.job, job->pid);
                    } else trace(tf, start, "released", event.job, job->pid);
                } else {
                    ++leaked; trace(tf, start, "permit-lost", event.job, job->pid);
                }
            }
            if (sem_post(&reaper.consumed)) { internal_error = true; break; }
        } else internal_error = true;
    }
    if (internal_error) {
        atomic_store(&reaper.stop, true);
        for (int i = 0; i < c.jobs; ++i) if (!jobs[i].reaped) kill(jobs[i].pid, SIGKILL);
        sem_post(&reaper.consumed);
    }
    pthread_join(watcher, NULL);
    if (internal_error) {
        for (int i = 0; i < c.jobs; ++i) {
            if (!jobs[i].reaped) {
                while (waitpid(jobs[i].pid, NULL, 0) < 0 && errno == EINTR) {}
            }
        }
    }
    int available = -1;
    if (sem_getvalue(&slots, &available)) internal_error = true;
    bool capacity_ok = max_active <= c.slots && active == 0 && available + leaked == c.slots;
    bool restored = available == c.slots;
    bool progress = !timeout && !stalled && completed + injected == c.jobs && unexpected == 0;
    bool passed = !internal_error && capacity_ok && restored && progress && injected == c.victims;
    double wall = now_ms() - start;
    struct rusage usage_data;
    memset(&usage_data, 0, sizeof usage_data);
    getrusage(RUSAGE_SELF, &usage_data);
    double cpu = usage_data.ru_utime.tv_sec * 1000.0 + usage_data.ru_utime.tv_usec / 1000.0 +
                 usage_data.ru_stime.tv_sec * 1000.0 + usage_data.ru_stime.tv_usec / 1000.0;
    FILE *report = fopen(c.report, "w");
    if (!report) { perror("report"); fclose(tf); sem_destroy(&slots); return 1; }
    fprintf(report,
        "{\n  \"schema_version\": 1,\n  \"policy\": \"%s\",\n  \"monitor\": \"%s\",\n"
        "  \"fault\": \"%s\",\n  \"jobs\": %d,\n  \"slots\": %d,\n  \"requested_victims\": %d,\n"
        "  \"completed\": %d,\n  \"faults_injected\": %d,\n  \"reclaimed\": %d,\n"
        "  \"leaked\": %d,\n  \"cancelled\": %d,\n  \"unexpected_worker_errors\": %d,\n"
        "  \"max_active\": %d,\n  \"available_final\": %d,\n  \"timed_out\": %s,\n  \"resource_stalled\": %s,\n"
        "  \"capacity_accounting_ok\": %s,\n  \"resources_restored\": %s,\n"
        "  \"progress_ok\": %s,\n  \"passed\": %s,\n  \"internal_error\": %s,\n"
        "  \"wall_ms\": %.3f,\n  \"supervisor_cpu_ms\": %.3f,\n  \"reaper_checks\": %d,\n"
        "  \"mean_recovery_ms\": %.3f,\n  \"max_recovery_ms\": %.3f\n}\n",
        c.policy, c.monitor, c.fault, c.jobs, c.slots, c.victims, completed, injected, reclaimed,
        leaked, cancelled, unexpected, max_active, available, timeout ? "true" : "false", stalled ? "true" : "false",
        capacity_ok ? "true" : "false", restored ? "true" : "false", progress ? "true" : "false",
        passed ? "true" : "false", internal_error ? "true" : "false", wall, cpu,
        atomic_load(&reaper.checks), injected ? recovery_total / injected : 0.0, recovery_max);
    bool report_error = ferror(report) != 0;
    if (fclose(report)) report_error = true;
    fclose(tf); close(events[0]); close(events[1]); sem_destroy(&slots);
    sem_destroy(&reaper.consumed);
    for (int i = 0; i < c.jobs; ++i) sem_destroy(&gates[i]);
    munmap(gates, sizeof(sem_t) * (size_t)c.jobs);
    printf("%s | policy=%s monitor=%s fault=%s | completed=%d/%d lost=%d reclaimed=%d | %.1f ms\n",
           passed ? "PASS" : "FAIL", c.policy, c.monitor, c.fault, completed, c.jobs, leaked, reclaimed, wall);
    return internal_error || report_error ? 1 : passed ? 0 : 2;
}
