export PATH="/tmp/apx/gnu/bin:$HOME/.zig:$PATH"
export TARGET="mipsel-linux-musl"
export CC="zig cc -target mipsel-linux-musl -mcpu=mips32r2 -msoft-float"
export CXX="zig c++ -target mipsel-linux-musl -mcpu=mips32r2 -msoft-float"
export SYSROOT=/tmp/apx/sysroot
export PKG_CONFIG_PATH="$SYSROOT/usr/lib/pkgconfig:$SYSROOT/usr/share/pkgconfig"
