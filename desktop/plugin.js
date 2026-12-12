// SSH Environments, app half: button next to the message box, "new environment" dialog, settings page.
// Loaded without a build step: no JSX, only `h()`.
import {
  atom, Button, Checkbox, cn, Codicon, COMPOSER_AREAS, ConfirmDialog, Dialog, DialogContent, DialogDescription,
  DialogFooter, DialogHeader, DialogTitle, host, Input, PALETTE_AREA, Popover, PopoverContent, PopoverTrigger,
  SegmentedControl, Tip, useValue
} from '@hermes/plugin-sdk'
import { createElement as h, useEffect, useState } from 'react'

const $envs = atom([])          // saved environments
const $attached = atom([])      // ids attached to the chat in front
const $pending = atom([])       // ids chosen in a new chat, which has no id yet
const $form = atom(null)        // null = closed, otherwise { env, attachOnSave }
const $offline = atom('')       // why the backend does not answer
let rest = null
let armedAt = 0                 // when the first message of a new chat was sent

const sessionId = () => host.state.focusedStoredSessionId.get() || ''
const message = error => String(error?.detail || error?.message || error).replace(/^Error:\s*/, '')
const address = env => `${env.user}@${env.host}${env.port === 22 ? '' : `:${env.port}`}`

async function refresh() {
  const session = sessionId()
  try {
    const state = await rest(`/state?session=${encodeURIComponent(session)}`)
    $envs.set(state.envs)
    $offline.set('')
    if (session === sessionId()) $attached.set(state.attached)
  } catch (error) {
    $offline.set(message(error))
  }
}

// In a new chat the choice stays here until the first message is sent.
async function choose(ids) {
  const session = sessionId()
  if (!session) {
    $pending.set(ids)
    return
  }
  const before = $attached.get()
  $attached.set(ids)
  try {
    const state = await rest('/attach', { method: 'POST', body: { session, ids } })
    if (session === sessionId()) $attached.set(state.attached)
  } catch (error) {
    if (session === sessionId()) $attached.set(before)
    host.notify({ kind: 'error', message: message(error) })
  }
}

function useChosen() {
  const session = useValue(host.state.focusedStoredSessionId)
  const attached = useValue($attached)
  const pending = useValue($pending)
  return session ? attached : pending
}

const currentChoice = () => (sessionId() ? $attached.get() : $pending.get())

function Field({ label, hint, children }) {
  return h('label', { className: 'grid min-w-0 gap-1 text-xs text-(--ui-text-secondary)' },
    label, children, hint && h('span', { className: 'text-(--ui-text-tertiary)' }, hint))
}

const EMPTY = { name: '', host: '', user: '', port: '22', auth: 'password', password: '', key_path: '', cwd: '' }

function EnvForm({ env, attachOnSave }) {
  const [form, setForm] = useState(env ? { ...EMPTY, ...env, port: String(env.port) } : EMPTY)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const set = key => event => setForm(old => ({ ...old, [key]: event.target.value }))
  const close = () => $form.set(null)

  // "user@server:port" pasted into the address fills in the other fields.
  const splitAddress = () => {
    const match = /^(?:ssh:\/\/|ssh\s+)?(?:([^@\s]+)@)?([^:\s/]+)(?::(\d+))?$/.exec(form.host.trim())
    if (match) setForm(old => ({ ...old, host: match[2], user: match[1] || old.user, port: match[3] || old.port }))
  }

  const submit = async event => {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      const saved = await rest('/envs', { method: 'POST', body: form, timeoutMs: 60000 })
      // From here on the environment exists: a second attempt edits it instead of creating another.
      setForm(old => ({ ...old, id: saved.env.id, name: saved.env.name, password: '' }))
      await refresh()
      if (!saved.test.ok) {
        setError(`Saved, but the sign-in fails. ${saved.test.message}`)
        return
      }
      if (attachOnSave) await choose([...new Set([...currentChoice(), saved.env.id])])
      host.notify({ kind: 'success', message: `${saved.env.name}: signed in` })
      close()
    } catch (failure) {
      setError(message(failure))
    } finally {
      setBusy(false)
    }
  }

  const byPassword = form.auth === 'password'
  const hasPassword = Boolean(form.id) && env?.auth === 'password'
  return h(Dialog, { open: true, onOpenChange: open => !open && !busy && close() },
    h(DialogContent, { className: 'max-w-md' },
      h('form', { onSubmit: submit, className: 'grid gap-3', autoComplete: 'off' },
        h(DialogHeader, null,
          h(DialogTitle, null, env ? `Edit ${env.name}` : 'New SSH environment'),
          h(DialogDescription, null, 'The password is stored in this Mac’s Keychain and is not sent to the model.')),
        h('div', { className: 'grid gap-2', style: { gridTemplateColumns: '1fr 5rem' } },
          h(Field, { label: 'Address' }, h(Input, {
            autoFocus: true, required: true, value: form.host, onChange: set('host'), onBlur: splitAddress,
            placeholder: 'server.example.com', spellCheck: false })),
          h(Field, { label: 'Port' }, h(Input, {
            value: form.port, onChange: set('port'), inputMode: 'numeric', placeholder: '22' }))),
        h('div', { className: 'grid grid-cols-2 gap-2' },
          h(Field, { label: 'User' }, h(Input, {
            required: true, value: form.user, onChange: set('user'), placeholder: 'root', spellCheck: false })),
          h(Field, { label: 'Name' }, h(Input, {
            value: form.name, onChange: set('name'), placeholder: form.host || 'Production', maxLength: 40 }))),
        h(SegmentedControl, {
          value: form.auth, onChange: auth => setForm(old => ({ ...old, auth })),
          options: [{ id: 'password', label: 'Password' }, { id: 'key', label: 'SSH key' }] }),
        byPassword
          ? h(Field, { label: 'Password' }, h(Input, {
              type: 'password', value: form.password, onChange: set('password'), autoComplete: 'new-password',
              placeholder: hasPassword ? 'Leave empty to keep it' : '' }))
          : h(Field, { label: 'Key file (optional)' }, h(Input, {
              value: form.key_path, onChange: set('key_path'), placeholder: '~/.ssh/id_ed25519', spellCheck: false })),
        h(Field, { label: 'Initial folder (optional)' }, h(Input, {
          value: form.cwd, onChange: set('cwd'), placeholder: '/var/www', spellCheck: false })),
        error && h('p', { role: 'alert', className: 'text-xs text-destructive' }, error),
        h(DialogFooter, null,
          h(Button, { type: 'button', variant: 'ghost', disabled: busy, onClick: close }, 'Cancel'),
          h(Button, { type: 'submit', disabled: busy }, busy ? 'Testing…' : 'Save and test')))))
}

function IconAction({ label, icon, ...props }) {
  return h(Tip, { label }, h(Button, { type: 'button', size: 'icon-xs', variant: 'ghost', 'aria-label': label, ...props },
    h(Codicon, { name: icon })))
}

function EnvActions({ env, onDelete, beforeOpen }) {
  const [testing, setTesting] = useState(false)
  const test = async () => {
    setTesting(true)
    try {
      const result = await rest(`/envs/${env.id}/test`, { method: 'POST', timeoutMs: 60000 })
      host.notify({ kind: result.ok ? 'success' : 'error',
        message: result.ok ? `${env.name}: signed in` : `${env.name}: ${result.message}` })
    } catch (error) {
      host.notify({ kind: 'error', message: message(error) })
    } finally {
      setTesting(false)
    }
  }
  return h('div', { className: 'flex shrink-0 items-center' },
    h(IconAction, { label: `Test ${env.name}`, icon: testing ? 'loading' : 'debug-disconnect',
      disabled: testing, onClick: test }),
    h(IconAction, { label: `Edit ${env.name}`, icon: 'edit',
      onClick: () => { beforeOpen?.(); $form.set({ env }) } }),
    onDelete && h(IconAction, { label: `Delete ${env.name}`, icon: 'trash', onClick: () => onDelete(env) }))
}

function EnvText({ env }) {
  return h('span', { className: 'grid min-w-0 flex-1 text-left' },
    h('span', { className: 'truncate text-xs text-(--ui-text-primary)' }, env.name),
    env.name !== env.host || env.port !== 22
      ? h('span', { className: 'truncate text-[0.6875rem] text-(--ui-text-tertiary)' }, address(env)) : null)
}

function Offline() {
  const reason = useValue($offline)
  return reason ? h('p', { role: 'alert', className: 'px-1 py-1 text-xs text-destructive' },
    `The plugin does not respond: ${reason}`) : null
}

// Button next to the "+": a list with checkboxes, tick as many as you like.
function ComposerButton() {
  const [open, setOpen] = useState(false)
  const envs = useValue($envs)
  const chosen = useChosen()
  const names = envs.filter(env => chosen.includes(env.id)).map(env => env.name)
  const label = names.length === 0 ? 'SSH' : names.length === 1 ? names[0] : `${names.length} servers`
  const toggle = id => choose(chosen.includes(id) ? chosen.filter(other => other !== id) : [...chosen, id])
  return h(Popover, { open, onOpenChange: next => { setOpen(next); if (next) void refresh() } },
    h(PopoverTrigger, { asChild: true },
      h(Button, {
        type: 'button', variant: 'ghost', size: 'sm', title: names.length ? `SSH: ${names.join(', ')}` : 'Attach SSH servers',
        className: cn('h-(--composer-control-size) max-w-40', names.length > 0 && 'text-primary hover:text-primary') },
        h(Codicon, { name: 'remote' }), h('span', { className: 'truncate' }, label))),
    h(PopoverContent, { align: 'start', side: 'top', className: 'w-80' },
      h(Offline),
      envs.length === 0
        ? h('p', { className: 'px-1 py-1 text-xs text-(--ui-text-secondary)' }, 'No environments saved.')
        : h('div', { className: 'grid max-h-72 gap-0.5 overflow-y-auto' }, envs.map(env =>
            h('div', { key: env.id, className: 'flex items-center gap-1 rounded px-1 hover:bg-(--chrome-action-hover)' },
              h('label', { className: 'flex min-w-0 flex-1 cursor-pointer items-center gap-2 py-1.5' },
                h(Checkbox, { checked: chosen.includes(env.id), 'aria-label': `Attach ${env.name}`,
                  className: 'border-(--ui-text-tertiary)', onCheckedChange: () => void toggle(env.id) }),
                h(EnvText, { env })),
              h(EnvActions, { env, beforeOpen: () => setOpen(false) })))),
      h('div', { className: 'mt-1 border-t border-(--ui-stroke-secondary) pt-1' },
        h(Button, { type: 'button', variant: 'ghost', size: 'sm', className: 'w-full justify-start px-1',
          onClick: () => { setOpen(false); $form.set({ attachOnSave: true }) } },
          h(Codicon, { name: 'add' }), 'New environment'))))
}

function SettingsPage() {
  const envs = useValue($envs)
  const [doomed, setDoomed] = useState(null)
  useEffect(() => void refresh(), [])
  return h('div', { className: 'grid gap-3' },
    h('div', { className: 'flex items-center justify-between gap-3' },
      h('p', { className: 'text-xs text-(--ui-text-secondary)' },
        'Servers Hermes can connect to. Pick them in each chat with the SSH button next to the message box.'),
      h(Button, { type: 'button', size: 'sm', onClick: () => $form.set({}) }, 'New environment')),
    h(Offline),
    envs.length === 0 && h('p', { className: 'text-xs text-(--ui-text-tertiary)' }, 'No environments saved.'),
    envs.map(env => h('div', { key: env.id,
      className: 'flex items-center gap-2 border-b border-(--ui-stroke-secondary) py-2' },
      h(EnvText, { env }), h(EnvActions, { env, onDelete: setDoomed }))),
    doomed && h(ConfirmDialog, {
      open: true, destructive: true, title: `Delete ${doomed.name}?`, confirmLabel: 'Delete', cancelLabel: 'Cancel',
      description: 'Removes the environment from every chat and deletes its password from the Keychain.',
      onClose: () => setDoomed(null),
      onConfirm: async () => { await rest(`/envs/${doomed.id}`, { method: 'DELETE' }); await refresh() } }))
}

// One dialog for the whole app, mounted in the status bar.
function FormHost() {
  const form = useValue($form)
  return form ? h(EnvForm, { key: form.env?.id || 'new', ...form }) : null
}

export default {
  id: 'ssh-environments',
  name: 'SSH Environments',
  description: 'SSH servers with password or key sign-in; attach one or more to a chat.',
  register(ctx) {
    rest = ctx.rest
    ctx.registerMany([
      { id: 'button', area: COMPOSER_AREAS.leading, order: 50, render: () => h(ComposerButton) },
      { id: 'form', area: 'statusBar.right', order: 999, render: () => h(FormHost) },
      { id: 'arm', area: COMPOSER_AREAS.middleware, data: { handler: async draft => {
        if (!sessionId() && $pending.get().length > 0) {
          armedAt = Date.now()
          await rest('/pending', { method: 'POST', body: { ids: $pending.get() } })
        }
        return draft
      } } },
      { id: 'new', area: PALETTE_AREA, data: { id: 'ssh-environments.new', label: 'New SSH environment',
        keywords: ['ssh', 'server', 'password'], run: () => $form.set({ attachOnSave: true }) } }
    ])
    ctx.registerSettingsPage?.({ id: 'settings', title: 'SSH Environments', icon: 'remote', render: () => h(SettingsPage) })
    ctx.onDispose(host.state.focusedStoredSessionId.subscribe(session => {
      $attached.set([])
      // The new chat just got its id: the choice becomes its own.
      if (session && armedAt && Date.now() - armedAt < 60000) {
        const ids = $pending.get()
        armedAt = 0
        $pending.set([])
        void choose(ids)
      } else {
        void refresh()
      }
    }))
    ctx.onDispose(() => $form.set(null))
  }
}
