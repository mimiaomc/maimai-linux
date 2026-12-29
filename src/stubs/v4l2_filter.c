#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <dlfcn.h>
#include <unistd.h>
#include <linux/videodev2.h>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <netinet/in.h>
#include <arpa/inet.h>
#include <fcntl.h>
#include <errno.h>
#include <stdarg.h>
#include <ftw.h>
#include <limits.h>

typedef int (*real_open_t)(const char *pathname, int flags, mode_t mode);
typedef int (*real_openat_t)(int dirfd, const char *pathname, int flags, mode_t mode);
typedef int (*ftw64_cb_t)(const char *fpath, const struct stat64 *sb, int typeflag);
typedef int (*real_ftw64_t)(const char *dirpath, ftw64_cb_t fn, int nopenfd);
typedef int (*real_bind_t)(int sockfd, const struct sockaddr *addr, socklen_t addrlen);

static real_open_t real_open = NULL;
static real_open_t real_open64 = NULL;
static real_openat_t real_openat = NULL;
static real_openat_t real_openat64 = NULL;
static real_ftw64_t real_ftw64 = NULL;
static real_bind_t real_bind = NULL;

static void get_game_fonts_dir(char *out, size_t out_sz) {
    out[0] = '\0';
    char exe_path[PATH_MAX];
    ssize_t len = readlink("/proc/self/exe", exe_path, sizeof(exe_path) - 1);
    if (len > 0) {
        exe_path[len] = '\0';
        char *slash = strrchr(exe_path, '/');
        if (slash) {
            *slash = '\0';
            size_t dlen = strlen(exe_path);
            if (dlen + 7 <= out_sz) {
                memcpy(out, exe_path, dlen);
                memcpy(out + dlen, "/Fonts", 7);
                return;
            }
        }
    }
    snprintf(out, out_sz, "Fonts");
}

__attribute__((constructor))
static void init_syms(void) {
    real_open = (real_open_t)dlsym(RTLD_NEXT, "open");
    real_open64 = (real_open_t)dlsym(RTLD_NEXT, "open64");
    if (!real_open64) real_open64 = real_open;
    real_openat = (real_openat_t)dlsym(RTLD_NEXT, "openat");
    real_openat64 = (real_openat_t)dlsym(RTLD_NEXT, "openat64");
    if (!real_openat64) real_openat64 = real_openat;
    real_ftw64 = (real_ftw64_t)dlsym(RTLD_NEXT, "ftw64");
    real_bind = (real_bind_t)dlsym(RTLD_NEXT, "bind");
}

/*
 * Windows Winsock delivers subnet UDP broadcasts (e.g. 192.168.1.255:50100..50103)
 * to UDP sockets bound to a local unicast IPv4 address, whereas Linux drops them
 * unless bound to INADDR_ANY (0.0.0.0). Rebinding non-loopback listening UDP sockets
 * to 0.0.0.0 enables PartyLink LAN synchronization (Advertise, DeliveryChecker,
 * Setting, and bidirectional Party recruitment) as well as offline virtual LAN IPs.
 */
int bind(int sockfd, const struct sockaddr *addr, socklen_t addrlen) {
    if (!real_bind) real_bind = (real_bind_t)dlsym(RTLD_NEXT, "bind");
    if (!real_bind) {
        errno = ENOSYS;
        return -1;
    }

    if (addr && addrlen >= (socklen_t)sizeof(struct sockaddr_in) && addr->sa_family == AF_INET) {
        const struct sockaddr_in *sin = (const struct sockaddr_in *)addr;
        uint16_t port = ntohs(sin->sin_port);
        uint32_t ip_h = ntohl(sin->sin_addr.s_addr);
        if (port != 0 && ip_h != INADDR_ANY && (ip_h >> 24) != 127 &&
            !IN_MULTICAST(ip_h) && ip_h != INADDR_BROADCAST) {
            int sock_type = 0;
            socklen_t optlen = sizeof(sock_type);
            if (getsockopt(sockfd, SOL_SOCKET, SO_TYPE, &sock_type, &optlen) == 0 &&
                sock_type == SOCK_DGRAM) {
                int reuse = 1;
                (void)setsockopt(sockfd, SOL_SOCKET, SO_REUSEADDR, &reuse, sizeof(reuse));
                struct sockaddr_in any_sin;
                memcpy(&any_sin, sin, sizeof(any_sin));
                any_sin.sin_addr.s_addr = htonl(INADDR_ANY);
                int rc = real_bind(sockfd, (const struct sockaddr *)&any_sin, sizeof(any_sin));
                if (rc == 0) {
                    char ip_str[INET_ADDRSTRLEN];
                    if (inet_ntop(AF_INET, &sin->sin_addr, ip_str, sizeof(ip_str))) {
                        fprintf(stderr, "[UDP Broadcast Fix] Rebound UDP socket %s:%u -> 0.0.0.0:%u\n",
                                ip_str, (unsigned)port, (unsigned)port);
                    }
                    return 0;
                }
            }
        }
    }

    return real_bind(sockfd, addr, addrlen);
}

int ftw64(const char *dirpath, ftw64_cb_t fn, int nopenfd) {
    if (!real_ftw64) real_ftw64 = (real_ftw64_t)dlsym(RTLD_NEXT, "ftw64");
    if (!real_ftw64) return -1;
    int ret = real_ftw64(dirpath, fn, nopenfd);
    const char * volatile dp = dirpath;
    if (ret == 0 && dp && strcmp(dp, "/usr/share/fonts") == 0) {
        char game_fonts[PATH_MAX];
        get_game_fonts_dir(game_fonts, sizeof(game_fonts));
        if (game_fonts[0] && access(game_fonts, R_OK | X_OK) == 0) {
            fprintf(stderr, "[Font Filter] Also scanning game Fonts dir: %s\n", game_fonts);
            int gret = real_ftw64(game_fonts, fn, nopenfd);
            if (gret != 0) ret = gret;
        }
    }
    return ret;
}

static int is_valid_color_webcam(int fd) {
    struct v4l2_fmtdesc fmtdesc;
    memset(&fmtdesc, 0, sizeof(fmtdesc));
    fmtdesc.type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
    fmtdesc.index = 0;
    while (ioctl(fd, VIDIOC_ENUM_FMT, &fmtdesc) == 0) {
        if (fmtdesc.pixelformat == V4L2_PIX_FMT_YUYV ||
            fmtdesc.pixelformat == V4L2_PIX_FMT_MJPEG ||
            fmtdesc.pixelformat == V4L2_PIX_FMT_RGB24 ||
            fmtdesc.pixelformat == V4L2_PIX_FMT_BGR24) {
            return 1;
        }
        fmtdesc.index++;
    }
    return 0;
}

int open(const char *pathname, int flags, ...) {
    mode_t mode = 0;
    if (__builtin_expect(flags & (O_CREAT | O_TMPFILE), 0)) {
        va_list args; va_start(args, flags); mode = va_arg(args, mode_t); va_end(args);
    }
    int fd = real_open ? real_open(pathname, flags, mode) : -1;
    const char * volatile p = pathname;
    if (__builtin_expect(fd >= 0 && p && p[0] == '/' && strncmp(p, "/dev/video", 10) == 0, 0)) {
        if (!is_valid_color_webcam(fd)) {
            fprintf(stderr, "[V4L2 Filter] Filtered out unsupported/metadata device: %s\n", p);
            close(fd);
            errno = ENOENT;
            return -1;
        }
        fprintf(stderr, "[V4L2 Filter] Allowed color webcam device: %s\n", p);
    }
    return fd;
}

int open64(const char *pathname, int flags, ...) {
    mode_t mode = 0;
    if (__builtin_expect(flags & (O_CREAT | O_TMPFILE), 0)) {
        va_list args; va_start(args, flags); mode = va_arg(args, mode_t); va_end(args);
    }
    int fd = real_open64 ? real_open64(pathname, flags, mode) : -1;
    const char * volatile p = pathname;
    if (__builtin_expect(fd >= 0 && p && p[0] == '/' && strncmp(p, "/dev/video", 10) == 0, 0)) {
        if (!is_valid_color_webcam(fd)) {
            fprintf(stderr, "[V4L2 Filter] Filtered out unsupported/metadata device: %s\n", p);
            close(fd);
            errno = ENOENT;
            return -1;
        }
        fprintf(stderr, "[V4L2 Filter] Allowed color webcam device: %s\n", p);
    }
    return fd;
}

int openat(int dirfd, const char *pathname, int flags, ...) {
    mode_t mode = 0;
    if (__builtin_expect(flags & (O_CREAT | O_TMPFILE), 0)) {
        va_list args; va_start(args, flags); mode = va_arg(args, mode_t); va_end(args);
    }
    int fd = real_openat ? real_openat(dirfd, pathname, flags, mode) : -1;
    const char * volatile p = pathname;
    if (__builtin_expect(fd >= 0 && p && p[0] == '/' && strncmp(p, "/dev/video", 10) == 0, 0)) {
        if (!is_valid_color_webcam(fd)) {
            fprintf(stderr, "[V4L2 Filter] Filtered out unsupported/metadata device: %s\n", p);
            close(fd);
            errno = ENOENT;
            return -1;
        }
        fprintf(stderr, "[V4L2 Filter] Allowed color webcam device: %s\n", p);
    }
    return fd;
}

int openat64(int dirfd, const char *pathname, int flags, ...) {
    mode_t mode = 0;
    if (__builtin_expect(flags & (O_CREAT | O_TMPFILE), 0)) {
        va_list args; va_start(args, flags); mode = va_arg(args, mode_t); va_end(args);
    }
    int fd = real_openat64 ? real_openat64(dirfd, pathname, flags, mode) : -1;
    const char * volatile p = pathname;
    if (__builtin_expect(fd >= 0 && p && p[0] == '/' && strncmp(p, "/dev/video", 10) == 0, 0)) {
        if (!is_valid_color_webcam(fd)) {
            fprintf(stderr, "[V4L2 Filter] Filtered out unsupported/metadata device: %s\n", p);
            close(fd);
            errno = ENOENT;
            return -1;
        }
        fprintf(stderr, "[V4L2 Filter] Allowed color webcam device: %s\n", p);
    }
    return fd;
}
