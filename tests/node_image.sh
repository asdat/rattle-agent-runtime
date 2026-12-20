#!/usr/bin/env bash
# Build a disposable RAM-only PostgreSQL guest using Ubuntu 24.04 runner packages.
set -euo pipefail
out=$(realpath "$1")
pg=$(pg_config --bindir)
root="$out/guest"
mkdir -p "$root"/{bin,dev,etc,proc,sys,tmp,run,dev/shm}
cd "$out"
# Use the matching generic kernel and modules without installing a new boot kernel.
image=$(apt-cache depends linux-image-virtual | awk '/Depends: linux-image-[0-9]/{print $2; exit}')
test -n "$image"
release=${image#linux-image-}
apt-get download "$image" "linux-modules-$release" busybox-static
for deb in *.deb; do dpkg-deb -x "$deb" packages; done
cp "packages/boot/vmlinuz-$release" kernel
cp "$(find packages -type f -name busybox -print -quit)" "$root/bin/busybox"
ln -s busybox "$root/bin/sh"
if [ ! -e packages/lib ]; then ln -s usr/lib packages/lib; fi
depmod -b "$out/packages" "$release"
modprobe -d "$out/packages" -S "$release" --show-depends virtio_net >modules.net
modprobe -d "$out/packages" -S "$release" --show-depends virtio_pci >modules.pci
touch "$root/modules"
cat modules.net modules.pci | awk '$1=="insmod" && !seen[$2]++ {print $2}' | while read -r module; do
    dest=/bin/$(basename "${module%.zst}")
    case "$module" in
      *.zst) zstd -dq "$module" -o "$root$dest" ;;
      *) cp "$module" "$root$dest" ;;
    esac
    echo "/bin/busybox insmod $dest" >>"$root/modules"
done
cp --parents "$pg/postgres" "$root"
cp /usr/bin/setpriv "$root/bin/drop-privileges"
ldd "$pg/postgres" /usr/bin/setpriv | awk '/=> \//{print $3} NF > 1 && $1 ~ /^\//{print $1}' | while read -r lib; do
    cp -L --parents "$lib" "$root"
done
cp -r --parents "$(pg_config --pkglibdir)" "$(pg_config --sharedir)" /usr/share/zoneinfo "$root"
printf 'root:x:0:0:root:/:/bin/sh\npostgres:x:1001:1001:postgres:/data:/bin/sh\n' >"$root/etc/passwd"
printf 'root:x:0:\npostgres:x:1001:\n' >"$root/etc/group"
umask 077
openssl rand -hex 24 >pw
"$pg/initdb" -D "$root/data" -U postgres --no-locale -E UTF8 --auth-local=trust --auth-host=scram-sha-256 --pwfile=pw >/dev/null
printf 'host all postgres 10.0.2.0/24 scram-sha-256\nhost replication postgres 10.0.2.0/24 scram-sha-256\n' >>"$root/data/pg_hba.conf"
cat >"$root/init" <<'GUEST'
#!/bin/sh
set -ex
/bin/busybox mount -t proc proc /proc
/bin/busybox --install -s /bin
mount -t sysfs sys /sys
mount -t devtmpfs dev /dev
exec >/dev/console 2>&1
mkdir -p /dev/shm
mount -t tmpfs tmpfs /dev/shm
. /modules
ifconfig lo 127.0.0.1 up
ifconfig eth0 10.0.2.15 netmask 255.255.255.0 up
chown -R postgres:postgres /data
chmod 1777 /tmp /dev/shm
echo RATTLE_GUEST_READY
exec /bin/drop-privileges --reuid=1001 --regid=1001 --clear-groups /usr/lib/postgresql/16/bin/postgres -D /data -h 10.0.2.15 -k /tmp -c shared_buffers=32MB -c jit=off -c synchronous_standby_names="*" -c synchronous_commit=remote_apply
GUEST
chmod 755 "$root/init"
(cd "$root"; find . -print0 | cpio --null -o -H newc --owner=0:0 | gzip -1 >"$out/initrd.gz")
