/* SPDX-License-Identifier: GPL-3.0-or-later */
/* joshuad [-s socket] [-c config] [-f] */
#define _DEFAULT_SOURCE
#define _POSIX_C_SOURCE 200809L
#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

#include "audio.h"
#include "config.h"
#include "engine.h"
#include "queue.h"
#include "roms.h"
#include "server.h"
#include "synth.h"
#include "times.h"
#include "vocabs.h"

#define DEFAULT_SOCKET "/run/joshua.sock"
#define DEFAULT_CONFIG "/etc/joshua.conf"

static void on_stop(int sig)
{
    (void)sig;
    server_stop_from_signal();
}

static void on_hup(int sig)
{
    (void)sig;
    server_reload_from_signal();
}

int main(int argc, char **argv)
{
    static config cfg;
    const char *sock = DEFAULT_SOCKET, *conf = DEFAULT_CONFIG;
    int fg = 0, opt;

    while ((opt = getopt(argc, argv, "s:c:f")) != -1) {
        switch (opt) {
        case 's': sock = optarg; break;
        case 'c': conf = optarg; break;
        case 'f': fg = 1; break;
        default:
            fprintf(stderr, "usage: joshuad [-s socket] [-c config] [-f]\n");
            return 2;
        }
    }
    if (optind != argc) {
        fprintf(stderr, "usage: joshuad [-s socket] [-c config] [-f]\n");
        return 2;
    }

    signal(SIGPIPE, SIG_IGN);
    if (config_load(&cfg, conf))
        return 1;
    times_set(cfg.log_times);
    engines_configure(&cfg);
    engines_init();
    roms_scan(cfg.rom_dir);
    vocabs_rescan(cfg.vocab_dir);
    vocabs_set_default(cfg.tms_vocab);
    if (server_init(&cfg, conf)) {
        perror("joshuad: pipe");
        return 1;
    }

    struct sigaction sa;
    memset(&sa, 0, sizeof sa);
    sa.sa_handler = on_stop;
    sigemptyset(&sa.sa_mask);
    sigaction(SIGTERM, &sa, NULL);
    sigaction(SIGINT, &sa, NULL);
    sa.sa_handler = on_hup;
    sigaction(SIGHUP, &sa, NULL);

    int lfd = server_listen(sock);
    if (lfd < 0)
        return 1;
    /* Keeps the working directory: a relative -s path is unlinked at exit. */
    if (!fg && daemon(1, 0)) {
        perror("joshuad: daemon");
        close(lfd);
        unlink(sock);
        return 1;
    }
    if (audio_start(&cfg) || synth_start()) {
        fprintf(stderr, "joshuad: cannot start worker threads\n");
        close(lfd);
        unlink(sock);
        return 1;
    }
    fprintf(stderr, "joshuad %d.%d listening on %s\n",
            JOSHUA_VERSION_MAJOR, JOSHUA_VERSION_MINOR, sock);

    int rc = server_run(lfd);
    queue_shutdown();
    close(lfd);
    unlink(sock);
    fprintf(stderr, "joshuad: stopped\n");
    return rc ? 1 : 0;
}
