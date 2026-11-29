#!/bin/sh
# Full soft-float rebuild chain for shairport-sync 4.3.4 (mipsel-linux-musl soft-float)
set -x
export PATH="/tmp/apx/gnu/bin:$HOME/.zig:$PATH"
export TARGET="mipsel-linux-musl"
export CC="zig cc -target mipsel-linux-musl -msoft-float"
export CXX="zig c++ -target mipsel-linux-musl -msoft-float"
export SYSROOT=/tmp/apx/sysroot
export PKG_CONFIG_PATH="$SYSROOT/usr/lib/pkgconfig"
unset AR RANLIB
CROSS=/tmp/airplay_extract/cross

echo "=== [1/12] expat ==="
cd $CROSS/expat-2.5.0 && make distclean > /dev/null 2>&1; ./configure --host=$TARGET --prefix=$SYSROOT/usr --enable-static --disable-shared --without-xmlwf --without-examples --without-tests > cfg.log 2>&1 && make > make.log 2>&1 && make install > inst.log 2>&1 && echo OK1

echo "=== [2/12] dbus ==="
cd $CROSS/dbus-1.12.20 && make distclean > /dev/null 2>&1; EXPAT_CFLAGS="-I$SYSROOT/usr/include" EXPAT_LIBS="-lexpat" ./configure --host=$TARGET --prefix=$SYSROOT/usr --disable-shared --without-x --disable-systemd --disable-user-session --disable-xml-docs --disable-doxygen-docs --disable-duck-type-docs --without-valgrind --with-dbus-user=root CFLAGS="-I$SYSROOT/usr/include" LDFLAGS="-L$SYSROOT/usr/lib" > cfg.log 2>&1 && make > make.log 2>&1 && make install > inst.log 2>&1 && echo OK2

echo "=== [3/12] alsa-lib ==="
cd $CROSS/alsa-lib-1.2.10 && make distclean > /dev/null 2>&1; ./configure --host=$TARGET --prefix=$SYSROOT/usr --enable-static --disable-shared --disable-python > cfg.log 2>&1 && make > make.log 2>&1 && make install > inst.log 2>&1 && echo OK3

echo "=== [4/12] popt ==="
cd $CROSS/popt-1.19 && make distclean > /dev/null 2>&1; ./configure --host=$TARGET --prefix=$SYSROOT/usr --enable-static --disable-shared --disable-nls > cfg.log 2>&1 && make > make.log 2>&1 && make install > inst.log 2>&1 && echo OK4

echo "=== [5/12] libconfig (C only) ==="
cd $CROSS/libconfig-1.7.3 && make distclean > /dev/null 2>&1; ./configure --host=$TARGET --prefix=$SYSROOT/usr --enable-static --disable-shared --disable-examples > cfg.log 2>&1 && cd lib && make > make.log 2>&1 && make install > inst.log 2>&1 && echo OK5

echo "=== [6/12] mbedTLS ==="
cd $CROSS/mbedtls-2.28.8 && make clean > /dev/null 2>&1; make CC="$CC" AR="zig ar" lib > make.log 2>&1 && echo OK6

echo "=== [7/12] libsodium ==="
cd $CROSS/libsodium-1.0.20 && make distclean > /dev/null 2>&1; ./configure --host=$TARGET --prefix=$SYSROOT/usr --enable-static --disable-shared --disable-pie > cfg.log 2>&1 && make > make.log 2>&1 && make install > inst.log 2>&1 && echo OK7

echo "=== [8/12] libplist ==="
cd $CROSS/libplist-2.3.0 && make distclean > /dev/null 2>&1; ./configure --host=$TARGET --prefix=$SYSROOT/usr --enable-static --disable-shared --without-cython > cfg.log 2>&1 && make > make.log 2>&1 && make install > inst.log 2>&1 && echo OK8

echo "=== [9/12] libgpg-error ==="
cd $CROSS/libgpg-error-1.47 && make distclean > /dev/null 2>&1; ./configure --host=$TARGET --prefix=$SYSROOT/usr --enable-static --disable-shared --disable-doc --disable-tests > cfg.log 2>&1 && make > make.log 2>&1 && make install > inst.log 2>&1 && echo OK9

echo "=== [10/12] libgcrypt ==="
cd $CROSS/libgcrypt-1.10.3 && make distclean > /dev/null 2>&1; cp $CROSS/libgpg-error-1.47/src/syscfg/lock-obj-pub.mipsel-unknown-linux-gnu.h src/lock-obj-pub.mipsel-unknown-linux-musl.h 2>/dev/null; GPG_ERROR_CONFIG=/tmp/apx/gnu/bin/gpg-error-config-fake ./configure --host=$TARGET --prefix=$SYSROOT/usr --enable-static --disable-shared --disable-doc --disable-tests > cfg.log 2>&1 && make > make.log 2>&1 && make install > inst.log 2>&1 && echo OK10

echo "=== [11/12] nqptp ==="
cd $CROSS/nqptp-1.2.4 && make distclean > /dev/null 2>&1; ac_cv_func_malloc_0_nonnull=yes ac_cv_func_realloc_0_nonnull=yes ./configure --host=$TARGET --prefix=$SYSROOT/usr > cfg.log 2>&1 && make > make.log 2>&1 && make install > inst.log 2>&1 && echo OK11

echo "=== [12/12] shairport-sync 4.3.4 ==="
cd $CROSS/shairport-sync-4.3.4 && make distclean > /dev/null 2>&1; AUTOPOINT=true autoreconf -vif > autogen.log 2>&1; for f in compile missing install-sh config.guess config.sub depcomp; do cp /tmp/apx/gnu/share/automake-1.17/$f . 2>/dev/null; done; CPPFLAGS="-I$SYSROOT/usr/include -I$CROSS/mbedtls-2.28.8/include -I$CROSS/libconfig-1.7.3/lib" LDFLAGS="-L$SYSROOT/usr/lib -L$CROSS/mbedtls-2.28.8/library -L$CROSS/libconfig-1.7.3/lib/.libs" LIBS="-lmbedx509 -lmbedcrypto" ./configure --host=$TARGET --prefix=/usr/local --sysconfdir=/usr/data/etc --with-alsa --with-ssl=mbedtls --with-avahi --with-airplay-2 --with-metadata --with-pipe > cfg.log 2>&1 && make -j4 > make.log 2>&1 && echo OK12 && echo "=== CHAIN COMPLETE ==="
