#!/bin/bash
# Debian's mkfs.ubifs/ubinize for the test images: mtd-utils 2.3.0-1 (trixie),
# the version in the board's Debian, as the amd64 build so that it runs on the
# build host. Fetched once from deb.debian.org, sha256-pinned, extracted
# without maintainer scripts into tests/dl/. The armhf build of the same
# package is in ../../test/qemu/dl/mtd-utils-armhf (same source, not run here).
set -euo pipefail
D=$(cd "$(dirname "$0")" && pwd)/dl
M=https://deb.debian.org/debian/pool/main
PKGS="
mtd-utils|$M/m/mtd-utils/mtd-utils_2.3.0-1_amd64.deb|4e04edebf19ac1531e8e5649baed2c555d6722896cabbefa3b7a98757cde63f8
libiniparser4|$M/i/iniparser/libiniparser4_4.2.6-1_amd64.deb|b6f9307cfec834d7dc69b6779181ba2487c709bae2be24ac4db9fee476a95acd
"
mkdir -p "$D"
for line in $PKGS; do
	IFS='|' read -r name url sha <<<"$line"
	deb=$D/$(basename "$url")
	if [ ! -f "$deb" ] || ! echo "$sha  $deb" | sha256sum -c --quiet 2>/dev/null; then
		echo "fetch $name"
		curl -sSf -o "$deb.part" "$url"
		mv "$deb.part" "$deb"
	fi
	echo "$sha  $deb" | sha256sum -c --quiet
	[ -d "$D/root" ] || mkdir -p "$D/root"
	dpkg-deb -x "$deb" "$D/root"
done
# wrapper: run with the package's own libiniparser
for t in mkfs.ubifs ubinize; do
	cat > "$D/$t" <<EOW
#!/bin/sh
LD_LIBRARY_PATH="$D/root/usr/lib/x86_64-linux-gnu\${LD_LIBRARY_PATH:+:\$LD_LIBRARY_PATH}" exec "$D/root/usr/sbin/$t" "\$@"
EOW
	chmod +x "$D/$t"
done
"$D/mkfs.ubifs" --version
"$D/ubinize" --version
