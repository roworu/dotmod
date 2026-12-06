# Encrypt part or all of a file

**You learn:** two ways to keep a secret out of a public repo. Encrypt a few values, or encrypt the
whole file.

!!! tip "Ready to use"
    Download [`examples/modules/ssh`](https://github.com/roworu/dotmod/tree/main/examples/modules/ssh) into your repo and enable it.

    ```
    curl -fsSL https://github.com/roworu/dotmod/archive/main.tar.gz | tar -xz -C ~/dotfiles/modules --strip-components=3 dotmod-main/examples/modules/ssh
    dotmod --repo ~/dotfiles enable ssh
    ```

The module has two files. The main config hides a few values. The second file is hidden whole.

```
modules/ssh/.ssh
├── config
└── config.d/work
```

dotmod uses age for both ways. `dotmod init` made your key. See [keys](../commands.md#keys).

## Part of a file: placeholders

```
--8<-- "examples/modules/ssh/.ssh/config"
```

`{{HOMELAB_HOST}}` and `{{HOMELAB_USER}}` are placeholders. Their values are not in the repo. They
live in `secrets.env.age`, an encrypted file you commit.

```
dotmod secrets edit
```

This decrypts the file, opens it in `$VISUAL` and encrypts it again when you save. Write one
`KEY=value` per line:

```
HOMELAB_HOST=10.0.0.7
HOMELAB_USER=admin
```

On `apply`, dotmod renders `~/.ssh/config` with the values filled in:

```
Include config.d/*

Host *
  ServerAliveInterval 60

Host homelab
  HostName 10.0.0.7
  User admin
  IdentityFile ~/.ssh/keys/homelab_key
```

- The result is a copy, not a symlink, because dotmod changed the content.
- A placeholder with no matching key stays as it is.
- `dotmod status` reports `edited` if you change the copy. `dotmod secrets pull ~/.ssh/config` takes
  your edit back into the repo.

## The whole file: `.age`

```
--8<-- "examples/modules/ssh/.ssh/config.d/work"
```

Here the host names themselves are private. Encrypt the whole file:

```
dotmod secrets encrypt modules/ssh/.ssh/config.d/work
```

```
>>> encrypted modules/ssh/.ssh/config.d/work -> modules/ssh/.ssh/config.d/work.age
```

dotmod writes `work.age` and deletes the plaintext. Commit the `.age` file. On `apply`, it decrypts
to `~/.ssh/config.d/work` with mode 0600.

The first line of the main config, `Include config.d/*`, makes ssh read every file in that folder. So
you can add more encrypted files later.

To change the file later:

```
dotmod secrets edit modules/ssh/.ssh/config.d/work.age
dotmod secrets cat modules/ssh/.ssh/config.d/work.age
```

`edit` decrypts, opens `$VISUAL` and encrypts again. `cat` prints the plaintext.

## Which one?

| | Placeholders | `.age` file |
|---|---|---|
| Hidden | only the values | the whole file |
| In the repo | readable file | encrypted blob |
| `git diff` | shows changes | needs `diff=age`, which `init` sets up |
| Use it for | one token or host in a long file | a file that is all private |

Decrypting asks for your identity passphrase on the terminal.

## Next

The [next example](fonts.md) is your first hook.
