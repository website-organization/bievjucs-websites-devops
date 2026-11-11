set -eu
test "$(id -u)" = 0
source_directory="$1"
test -f "$source_directory/server/hosting/nginx.conf"
dnf install -y nginx git curl tar python3 rsync policycoreutils-python-utils checkpolicy nftables
if ! id website-traefik >/dev/null 2>&1; then
    useradd --system --no-create-home --home-dir /var/lib/website-traefik --shell /sbin/nologin website-traefik
fi
if ! id website-domains >/dev/null 2>&1; then
    useradd --system --no-create-home --home-dir /var/lib/website-domains --shell /sbin/nologin website-domains
fi
usermod --lock website-traefik
usermod --lock website-domains
install -d -m 0755 -o root -g root /srv/website-project /opt/website-project/domains
install -d -m 0750 -o root -g website-traefik /etc/website-traefik
install -d -m 0755 -o root -g root /etc/website-domains
install -d -m 0755 -o root -g root /etc/nginx/website-transition
install -m 0644 -o root -g root "$source_directory/server/hosting/preview-export.conf" /etc/website-domains/preview-export.conf
install -d -m 0755 -o website-domains -g website-domains /srv/website-project/production-websites
install -d -m 0700 -o website-traefik -g website-traefik /var/lib/website-traefik
install -d -m 0700 -o website-domains -g website-domains /var/lib/website-domains
install -d -m 0755 -o website-domains -g website-domains /srv/website-project/domain-status /var/lib/website-routing
for module in domain_registry domain_status domain_reconcile domain_files domain_git_credentials domain_repository \
    domain_controller artifact_record production_archive production_transfer hosting_capacity hosting_metrics \
    hosting_resources mock_retirement; do
    install -m 0644 -o root -g root "$source_directory/controller/$module.py" "/opt/website-project/domains/$module.py"
done
install -m 0644 -o root -g root "$source_directory/server/hosting/nginx.conf" /etc/nginx/nginx.conf
install -m 0644 -o root -g root "$source_directory/server/hosting/traefik.yaml" /etc/website-traefik/traefik.yaml
install -m 0644 -o root -g root "$source_directory/server/hosting/origin.yaml" /var/lib/website-routing/origin.yaml
for service in website-traefik website-domains website-auth-network; do
    install -m 0644 -o root -g root "$source_directory/server/hosting/$service.service" "/etc/systemd/system/$service.service"
done
install -m 0644 -o root -g root "$source_directory/server/hosting/website-auth.nft" /etc/website-traefik/website-auth.nft
install -d -m 0755 -o root -g root /etc/systemd/system/nginx.service.d
install -m 0644 -o root -g root "$source_directory/server/hosting/nginx-network.conf" /etc/systemd/system/nginx.service.d/website-network.conf
install -m 0644 -o root -g root "$source_directory/server/website-domains.timer" /etc/systemd/system/website-domains.timer
archive="$(mktemp /tmp/website-traefik.XXXXXX)"
trap 'rm -f "$archive"' EXIT
curl --fail --silent --show-error --location --proto '=https' --tlsv1.2 --max-time 180 \
    https://github.com/traefik/traefik/releases/download/v3.7.13/traefik_v3.7.13_linux_amd64.tar.gz -o "$archive"
printf '%s  %s\n' 52cd039a34258dd61c617a95d69252bc6bcae27c520f338186c31c7fef8f6394 "$archive" | sha256sum --check --status
tar -xzf "$archive" -C /usr/local/bin traefik
chown root:root /usr/local/bin/traefik
chmod 0755 /usr/local/bin/traefik
semanage fcontext -a -t httpd_sys_content_t '/srv/website-project/production-websites(/.*)?' \
    || semanage fcontext -m -t httpd_sys_content_t '/srv/website-project/production-websites(/.*)?'
checkmodule -M -m -o /root/website_auth.mod "$source_directory/server/hosting/website_auth.te"
semodule_package -o /root/website_auth.pp -m /root/website_auth.mod
semodule -i /root/website_auth.pp
restorecon -RF /etc/nginx /usr/local/bin/traefik
nginx -t
systemd-analyze verify /etc/systemd/system/website-traefik.service /etc/systemd/system/website-domains.service
systemctl daemon-reload
/usr/local/bin/traefik version
