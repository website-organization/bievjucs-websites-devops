set -eu
test "$(id -u)" = 0
public_key="$1"
printf '%s\n' "$public_key" | grep -Eq '^ssh-ed25519 [A-Za-z0-9+/=]+( .*)?$'
test -d /srv/website-project
test "$(stat -c %u /srv/website-project)" = 0
test "$(stat -c %a /srv/website-project)" = 755
if ! id website-observer >/dev/null 2>&1; then
    useradd --system --no-create-home --home-dir / --shell /sbin/nologin website-observer
fi
usermod --lock website-observer
install -d -m 0755 -o root -g root /etc/ssh/authorized_keys
printf 'restrict,from="31.70.152.194" %s\n' "$public_key" > /etc/ssh/authorized_keys/website-observer
chmod 0644 /etc/ssh/authorized_keys/website-observer
cat > /etc/ssh/sshd_config.d/website-observer.conf <<'CONFIG'
Match User website-observer
    AuthorizedKeysFile /etc/ssh/authorized_keys/website-observer
    AuthenticationMethods publickey
    PasswordAuthentication no
    KbdInteractiveAuthentication no
    AllowTcpForwarding no
    AllowAgentForwarding no
    PermitTunnel no
    X11Forwarding no
    PermitTTY no
    PermitUserRC no
    ChrootDirectory /srv/website-project
    ForceCommand internal-sftp -R -d /
Match all
CONFIG
restorecon -RF /etc/ssh
sshd -t
systemctl reload sshd
