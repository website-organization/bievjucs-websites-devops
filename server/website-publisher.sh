set -eu
test "$(id -u)" = 0
public_key_file="$1"
ssh-keygen -l -f "$public_key_file" >/dev/null
test "$(wc -l < "$public_key_file")" = 1
public_key="$(cat "$public_key_file")"
case "$public_key" in
  ssh-ed25519\ *) ;;
  *) exit 1 ;;
esac
storage=/srv/website-project/websites
test ! -L "$storage"
if ! id website-publisher >/dev/null 2>&1; then
  useradd --system --create-home --home-dir /home/website-publisher --shell /bin/bash website-publisher
fi
test "$(id -u website-publisher)" != 0
test "$(id -nG website-publisher)" = website-publisher
test "$(getent passwd website-publisher | cut -d: -f6)" = /home/website-publisher
usermod --lock website-publisher
install -d -m 0755 -o root -g root /etc/ssh/authorized_keys
printf 'restrict %s\n' "$public_key" > /etc/ssh/authorized_keys/website-publisher
chown root:root /etc/ssh/authorized_keys/website-publisher
chmod 0644 /etc/ssh/authorized_keys/website-publisher
cat > /etc/ssh/sshd_config.d/website-publisher.conf <<'CONFIGURATION'
Match User website-publisher
    AuthorizedKeysFile /etc/ssh/authorized_keys/%u
    PasswordAuthentication no
    KbdInteractiveAuthentication no
    DisableForwarding yes
    PermitTTY no
Match all
CONFIGURATION
sshd -t
systemctl reload sshd
chmod 0700 /home/website-publisher
restorecon -RF /home/website-publisher
restorecon -RF /etc/ssh/authorized_keys
install -d -m 0755 -o website-publisher -g website-publisher "$storage"
if ! command -v semanage >/dev/null; then
  dnf install -y policycoreutils-python-utils
fi
semanage fcontext -a -t container_file_t "$storage(/.*)?" 2>/dev/null || semanage fcontext -m -t container_file_t "$storage(/.*)?"
restorecon -RF "$storage"
printf 'Website publisher configured without root, sudo or SSH forwarding rights.\n'
