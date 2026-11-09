set -eu
test "$(id -u)" = 0
source_directory="$1"
for path in /opt/website-project /opt/website-project/previews; do
    test ! -L "$path"
    install -d -m 0755 -o root -g root "$path"
done
if ! id website-previews >/dev/null 2>&1; then
    useradd --system --no-create-home --home-dir /nonexistent --shell /sbin/nologin website-previews
fi
test "$(id -u website-previews)" -ne 0
test "$(id -nG website-previews)" = website-previews
usermod --lock website-previews
for module in preview_prepare preview_routes; do
    install -m 0644 -o root -g root "$source_directory/controller/$module.py" "/opt/website-project/previews/$module.py"
done
for unit in website-preview-routes.service website-preview-routes.timer; do
    install -m 0644 -o root -g root "$source_directory/server/$unit" "/etc/systemd/system/$unit"
done
k3s kubectl apply -f "$source_directory/server/preview-rbac.yaml"
systemd-analyze verify /etc/systemd/system/website-preview-routes.service /etc/systemd/system/website-preview-routes.timer
systemctl daemon-reload
systemctl start website-preview-routes.service
systemctl enable --now website-preview-routes.timer
