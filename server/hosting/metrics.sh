set -eu
test "$(id -u)" = 0
source_directory="$1"
server_id="$2"
ipv4="$3"
storage="$4"
test -f "$source_directory/controller/hosting_metrics.py"
test -f "$source_directory/controller/hosting_resources.py"
python3 - "$server_id" "$ipv4" <<'PYTHON'
import ipaddress
import re
import sys
assert re.fullmatch(r'(?:server[1-9][0-9]*|dashboard)', sys.argv[1]) and len(sys.argv[1]) <= 32
assert str(ipaddress.IPv4Address(sys.argv[2])) == sys.argv[2] and ipaddress.ip_address(sys.argv[2]).is_global
PYTHON
case "$storage" in
    /srv/website-project/websites|/srv/website-project/production-websites) ;;
    *) exit 1 ;;
esac
test ! -L "$storage"
test -d "$storage"
for directory in /etc/website-hosting /opt/website-project/domains /srv/website-project/hosting-metrics; do
    test ! -L "$directory"
    install -d -m 0755 -o root -g root "$directory"
done
if test "$server_id" = dashboard && command -v selinuxenabled >/dev/null && selinuxenabled; then
    semanage fcontext -a -t container_file_t '/srv/website-project/hosting-metrics(/.*)?' \
        || semanage fcontext -m -t container_file_t '/srv/website-project/hosting-metrics(/.*)?'
    restorecon -RF /srv/website-project/hosting-metrics
fi
for module in hosting_metrics hosting_resources; do
    install -m 0644 -o root -g root "$source_directory/controller/$module.py" "/opt/website-project/domains/$module.py"
done
cat > /etc/website-hosting/metrics.conf <<CONFIGURATION
HOSTING_SERVER_ID=$server_id
HOSTING_IPV4=$ipv4
HOSTING_STORAGE=$storage
HOSTING_METRICS_FILE=/srv/website-project/hosting-metrics/status.json
CONFIGURATION
chown root:root /etc/website-hosting/metrics.conf
chmod 0644 /etc/website-hosting/metrics.conf
for unit in website-metrics.service website-metrics.timer; do
    install -m 0644 -o root -g root "$source_directory/server/hosting/$unit" "/etc/systemd/system/$unit"
done
systemd-analyze verify /etc/systemd/system/website-metrics.service /etc/systemd/system/website-metrics.timer
systemctl daemon-reload
systemctl start website-metrics.service
systemctl enable --now website-metrics.timer
printf '%s\n' 'Periodische Hosting-Messung eingerichtet; keine Zugangsdaten exportiert.'
