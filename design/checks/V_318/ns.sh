set -eu
B=$1; S=$2
mount --make-rprivate /
mount --bind "$B/h" /mnt
mount --bind "$B/opt" /opt
mount --bind /mnt/hosts /etc/hosts
mount --bind /mnt/cert.pem /etc/ssl/certs/ca-certificates.crt
for d in /tmp /var/tmp /run /home /dev/shm; do mount -t tmpfs -o mode=1777,size=512m tmpfs $d; done
mount --bind "$B@H@" @H@
cd /
ip link set lo up
python3 -I /mnt/server.py & 
sleep 1
exec setpriv --reuid 65534 --regid 65534 --clear-groups --no-new-privs --bounding-set=-all env -i HOME=@H@ LANG=C.UTF-8 PATH=/usr/bin:/bin:/usr/sbin SSL_CERT_FILE=/mnt/cert.pem bash "/mnt/$S"
