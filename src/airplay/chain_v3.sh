#!/bin/sh
export PATH="/tmp/apx/gnu/bin:$HOME/.zig:$PATH"
export TARGET="mipsel-linux-musl"
export CC="zig cc -target mipsel-linux-musl -msoft-float"
export CXX="zig c++ -target mipsel-linux-musl -msoft-float"
export SYSROOT=/tmp/apx/sysroot
export PKG_CONFIG_PATH="$SYSROOT/usr/lib/pkgconfig"
unset AR RANLIB
CROSS=/tmp/airplay_extract/cross
SRC=/tmp/airplay_extract/src
mkdir -p $SYSROOT/usr/include/sys $SYSROOT/usr/include/selinux
cat > $SYSROOT/usr/include/sys/apparmor.h << 'EOF'
#ifndef STUB_SYS_APPARMOR_H
#define STUB_SYS_APPARMOR_H
#include <sys/types.h>
#define AA_CLASS_DBUS 29
#define AA_DBUS_BIND 1u
#define AA_DBUS_EAVESDROP 2u
#define AA_DBUS_RECEIVE 3u
#define AA_DBUS_SEND 4u
#define AA_QUERY_CMD_LABEL_SIZE 32
static inline int aa_find_mountpoint(char **path) { (void)path; return -1; }
static inline int aa_is_enabled(void) { return 0; }
static inline int aa_getpeercon(int fd, int *len, char **label) { (void)fd; (void)len; (void)label; return -1; }
static inline int aa_getcon(char **label, int *trans) { (void)label; (void)trans; return -1; }
static inline int aa_query_label(uint32_t perm, char *query, size_t query_len, int *allowed, int *audit) { (void)perm; (void)query; (void)query_len; (void)allowed; (void)audit; return -1; }
#endif
EOF
cat > $SYSROOT/usr/include/selinux/selinux.h << 'EOF'
#ifndef STUB_SELINUX_H
#define STUB_SELINUX_H
#endif
EOF
cat > $SYSROOT/usr/include/selinux/avc.h << 'EOF'
#ifndef STUB_AVC_H
#define STUB_AVC_H
#include <sys/types.h>
#define SECSID_WILD 0xffffffffu
struct avc_memory_callback { void *(*calloc_func)(size_t n, size_t s); void (*free_func)(void *p); };
struct avc_log_callback { void (*log_func)(const char *fmt, ...); void (*audit_func)(void *, const char *, ...); void *data; };
struct avc_thread_callback { void *(*create_thread)(void (*run)(void)); void (*stop_thread)(void *thread); };
struct avc_lock_callback { void *(*alloc_lock)(void); void (*get_lock)(void *lock); void (*release_lock)(void *lock); void (*free_lock)(void *lock); };
typedef struct { unsigned int sclass; } security_id_t;
typedef unsigned int security_class_t;
struct security_class_mapping { const char *name; const char **values; };
#endif
EOF

echo "=== [1/12] expat ==="
cd $SRC/expat-2.5.0 && make distclean > /dev/null 2>&1; ./configure --host=$TARGET --prefix=$SYSROOT/usr --enable-static --disable-shared --without-xmlwf --without-examples --without-tests > cfg.log 2>&1 && make > make.log 2>&1 && make install > inst.log 2>&1 && echo OK1 || echo FAIL1

echo "=== [2/12] dbus ==="
cd $SRC/dbus-1.12.20 && make distclean > /dev/null 2>&1; EXPAT_CFLAGS="-I$SYSROOT/usr/include" EXPAT_LIBS="-lexpat" ./configure --host=$TARGET --prefix=$SYSROOT/usr --disable-shared --without-x --disable-systemd --disable-user-session --disable-xml-docs --disable-doxygen-docs --disable-duck-type-docs --without-valgrind --without-apparmor --disable-apparmor --disable-selinux --with-dbus-user=root CFLAGS="-I$SYSROOT/usr/include" LDFLAGS="-L$SYSROOT/usr/lib" > cfg.log 2>&1 && cd dbus && make > make.log 2>&1 && make install > inst.log 2>&1 && echo OK2 || echo FAIL2

echo "=== [3/12] alsa-lib ==="
cd $SRC/alsa-lib-1.2.10 && make distclean > /dev/null 2>&1; ./configure --host=$TARGET --prefix=$SYSROOT/usr --enable-static --disable-shared --disable-python > cfg.log 2>&1 && make > make.log 2>&1 && make install > inst.log 2>&1 && echo OK3 || echo FAIL3

echo "=== [4/12] popt ==="
cd $SRC/popt-1.19 && make distclean > /dev/null 2>&1; ./configure --host=$TARGET --prefix=$SYSROOT/usr --enable-static --disable-shared --disable-nls > cfg.log 2>&1 && make > make.log 2>&1 && make install > inst.log 2>&1 && echo OK4 || echo FAIL4

echo "=== [5/12] libconfig ==="
cd $SRC/libconfig-1.7.3 && make distclean > /dev/null 2>&1; ./configure --host=$TARGET --prefix=$SYSROOT/usr --enable-static --disable-shared --disable-examples > cfg.log 2>&1 && cd lib && mv libconfigcpp.c++ libconfigcpp.cpp 2>/dev/null; if [ -f Makefile ]; then sed "s/libconfigcpp\.c\+\+/libconfigcpp.cpp/g" Makefile > Makefile.tmp && mv Makefile.tmp Makefile; fi; make > make.log 2>&1 && make install > inst.log 2>&1 && echo OK5 || echo FAIL5

echo "=== [6/12] mbedTLS ==="
cd $SRC/mbedtls-2.28.8 && rm -rf library/*.o library/*.a; make CC="$CC" AR="zig ar" lib > make.log 2>&1 && echo OK6 || echo FAIL6

echo "=== [7/12] libsodium ==="
cd $SRC/libsodium-1.0.20 && make distclean > /dev/null 2>&1; ./configure --host=$TARGET --prefix=$SYSROOT/usr --enable-static --disable-shared --disable-pie > cfg.log 2>&1 && make > make.log 2>&1 && make install > inst.log 2>&1 && echo OK7 || echo FAIL7

echo "=== [8/12] libplist ==="
cd $SRC/libplist-2.3.0 && make distclean > /dev/null 2>&1; ./configure --host=$TARGET --prefix=$SYSROOT/usr --enable-static --disable-shared --without-cython > cfg.log 2>&1 && make > make.log 2>&1 && make install > inst.log 2>&1 && echo OK8 || echo FAIL8

echo "=== [9/12] libgpg-error ==="
cd $SRC/libgpg-error-1.47 && make distclean > /dev/null 2>&1; ./configure --host=$TARGET --prefix=$SYSROOT/usr --enable-static --disable-shared --disable-doc --disable-tests > cfg.log 2>&1 && make > make.log 2>&1 && make install > inst.log 2>&1 && echo OK9 || echo FAIL9

echo "=== [10/12] libgcrypt ==="
cd $SRC/libgcrypt-1.10.3 && make distclean > /dev/null 2>&1; GPG_ERROR_CONFIG=/tmp/apx/gnu/bin/gpg-error-config-fake ./configure --host=$TARGET --prefix=$SYSROOT/usr --enable-static --disable-shared --disable-doc --disable-tests > cfg.log 2>&1 && make -j4 > make.log 2>&1 && echo OK10 && make install > inst.log 2>&1 || { cd src && make > make2.log 2>&1 && make install > inst2.log 2>&1 && cp .libs/libgcrypt.a $SYSROOT/usr/lib/ && cp gcrypt.h gcrypt-module.h $SYSROOT/usr/include/ 2>/dev/null; echo OK10_LIB_ONLY; }

echo "=== [11/12] nqptp ==="
cd $SRC/nqptp-1.2.4 && make distclean > /dev/null 2>&1; ac_cv_func_malloc_0_nonnull=yes ac_cv_func_realloc_0_nonnull=yes ./configure --host=$TARGET --prefix=$SYSROOT/usr > cfg.log 2>&1 && make > make.log 2>&1 && make install > inst.log 2>&1 && echo OK11 || echo FAIL11

echo "=== [12/12] shairport-sync 4.3.4 ==="
cd $SRC/shairport-sync-4.3.4 && make distclean > /dev/null 2>&1; AUTOPOINT=true autoreconf -vif > autogen.log 2>&1; for f in compile missing install-sh config.guess config.sub depcomp; do cp /tmp/apx/gnu/share/automake-1.17/$f . 2>/dev/null; done; mkdir -p $SYSROOT/usr/include/dbus-1.0/dbus && cp $SRC/dbus-1.12.20/dbus/*.h $SYSROOT/usr/include/dbus-1.0/dbus/ 2>/dev/null; CPPFLAGS="-I$SYSROOT/usr/include -I$SRC/mbedtls-2.28.8/include -I$SRC/libconfig-1.7.3/lib" LDFLAGS="-L$SYSROOT/usr/lib -L$SRC/mbedtls-2.28.8/library -L$SRC/libconfig-1.7.3/lib/.libs" LIBS="-lmbedx509 -lmbedcrypto" ./configure --host=$TARGET --prefix=/usr/local --sysconfdir=/usr/data/etc --with-alsa --with-ssl=mbedtls --with-avahi --with-airplay-2 --with-metadata --with-pipe > cfg.log 2>&1 && make -j4 > make.log 2>&1 && echo OK12 && echo "=== CHAIN V3 COMPLETE ===" || { tail -8 cfg.log; grep -E "error:|undefined" make.log | head -8; echo FAIL12; }
