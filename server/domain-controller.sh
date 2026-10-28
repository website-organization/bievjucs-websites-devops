set -eu
test "$(id -u)" = 0
source_directory="$1"
test -d "$source_directory/controller"
if ! command -v git >/dev/null 2>&1; then
    dnf install -y git
fi
for directory in /opt/website-project /opt/website-project/domains /srv/website-project/domain-status /var/lib/website-domains; do
    test ! -L "$directory"
    test ! -e "$directory" || test -d "$directory"
done
if ! id website-domains >/dev/null 2>&1; then
    useradd --system --no-create-home --home-dir /var/lib/website-domains --shell /sbin/nologin website-domains
fi
usermod --lock website-domains
install -d -m 0755 -o root -g root /opt/website-project /opt/website-project/domains
install -d -m 0700 -o website-domains -g website-domains /var/lib/website-domains
install -d -m 0755 -o website-domains -g website-domains /srv/website-project/domain-status
for module in domain_registry domain_status domain_reconcile domain_git_credentials domain_repository domain_controller domain_prepare; do
    install -m 0644 -o root -g root "$source_directory/controller/$module.py" "/opt/website-project/domains/$module.py"
done
install -m 0644 -o root -g root "$source_directory/server/website-domains.service" /etc/systemd/system/website-domains.service
install -m 0644 -o root -g root "$source_directory/server/website-domains.timer" /etc/systemd/system/website-domains.timer
semanage fcontext -a -t container_file_t '/srv/website-project/domain-status(/.*)?' \
    || semanage fcontext -m -t container_file_t '/srv/website-project/domain-status(/.*)?'
restorecon -RF /srv/website-project/domain-status
k3s kubectl apply -f "$source_directory/server/domain-rbac.yaml"
systemd-analyze verify /etc/systemd/system/website-domains.service /etc/systemd/system/website-domains.timer
systemctl daemon-reload
systemctl enable --now website-domains.timer
systemctl start website-domains.service
