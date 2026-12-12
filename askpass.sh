#!/bin/sh
# Called by ssh (SSH_ASKPASS) when the server asks for the password. Answers password prompts only,
# never host key confirmations or passphrases. The Keychain item holds the password in base64.
case "$1" in
  *[Pp]assword*) ;;
  *) exit 1 ;;
esac
[ -n "$HERMES_SSH_ENV_ID" ] || exit 1
secret=$(/usr/bin/security find-generic-password -s hermes-ssh-environments -a "$HERMES_SSH_ENV_ID" -w 2>/dev/null) || exit 1
printf '%s' "$secret" | /usr/bin/base64 -d
echo
