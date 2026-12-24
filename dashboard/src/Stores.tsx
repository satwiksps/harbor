import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { ExternalLink } from "lucide-react";
import { api, errorMessage } from "./api";
import type { Server } from "./api";
import { ErrorBox, Modal, Spinner } from "./ui";

// WooCommerce opens this page with its form for a new key already showing.
const KEY_PAGE =
  "/wp-admin/admin.php?page=wc-settings&tab=advanced&section=keys&create-key=1";

export function keyPage(address: string) {
  const value = address.trim();
  try {
    const url = new URL(value.includes("://") ? value : `https://${value}`);
    if (!/^https?:$/.test(url.protocol) || !/\.|^localhost$/.test(url.hostname))
      return undefined;
    const path = url.pathname.split("/wp-")[0].replace(/\/$/, "");
    return url.origin + path + KEY_PAGE;
  } catch {
    return undefined;
  }
}

export function StoreEditor({
  store,
  onClose,
  onSaved,
  onFailed,
}: {
  store?: Server;
  onClose: () => void;
  onSaved: (store: Server) => Promise<void>;
  onFailed: () => Promise<void>;
}) {
  const [address, setAddress] = useState(store?.url ?? "");
  const [name, setName] = useState(store?.name ?? "");
  const [key, setKey] = useState("");
  const [secret, setSecret] = useState("");
  const [teamCanRead, setTeamCanRead] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const submitting = useRef(false);
  const addressField = useRef<HTMLInputElement>(null);
  useEffect(() => {
    // The dialog opens first and takes the focus, so autoFocus would be too early.
    if (!store) addressField.current?.focus();
  }, []);
  const moved = !!store && address.trim() !== store.url;
  const link = keyPage(address);
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (submitting.current) return;
    submitting.current = true;
    setBusy(true);
    setError("");
    try {
      const keys = key.trim() || secret.trim();
      const body = {
        ...(!store || moved ? { url: address.trim() } : {}),
        ...(name.trim() && name.trim() !== store?.name
          ? { name: name.trim() }
          : {}),
        ...(!store || keys
          ? { consumer_key: key.trim(), consumer_secret: secret.trim() }
          : {}),
        ...(!store ? { team_can_read: teamCanRead } : {}),
      };
      if (!Object.keys(body).length) {
        onClose();
        return;
      }
      await onSaved(
        await api<Server>(store ? `/stores/${store.id}` : "/stores", {
          method: store ? "PATCH" : "POST",
          body,
        }),
      );
    } catch (e) {
      setError(errorMessage(e));
      if (store) await onFailed();
    } finally {
      submitting.current = false;
      setBusy(false);
    }
  }
  return (
    <Modal
      title={store ? "Edit store" : "Connect a WooCommerce store"}
      busy={busy}
      onClose={onClose}
    >
      <form onSubmit={submit}>
        <p className="muted">
          {store
            ? "Leave the keys empty to keep the current ones."
            : "Reeve works with your store through an API key. It is encrypted, and AI clients never see it."}
        </p>
        <label>
          Store address
          <input
            required
            ref={addressField}
            disabled={busy}
            maxLength={2048}
            inputMode="url"
            autoCapitalize="none"
            spellCheck={false}
            value={address}
            onChange={(e) => setAddress(e.target.value)}
            placeholder="shop.example.com"
          />
        </label>
        {store && (
          <label>
            Name
            <input
              required
              disabled={busy}
              maxLength={100}
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
          </label>
        )}
        <div className="form-help">
          <strong>{store ? "Need new keys?" : "Create a key for Reeve"}</strong>
          <p>
            In WordPress, open WooCommerce, Settings, Advanced, REST API, and add
            a key with <b>Read/Write</b> access. Use <b>Read</b> if AI clients
            should only look things up.
          </p>
          {link && (
            <a href={link} target="_blank" rel="noopener noreferrer">
              Open that page in your store
              <ExternalLink size={13} aria-hidden="true" />
            </a>
          )}
        </div>
        <label>
          Consumer key
          <input
            required={!store || moved || !!secret}
            disabled={busy}
            maxLength={200}
            autoComplete="off"
            autoCapitalize="none"
            spellCheck={false}
            value={key}
            onChange={(e) => setKey(e.target.value)}
            placeholder="ck_"
          />
        </label>
        <label>
          Consumer secret
          <input
            type="password"
            required={!store || moved || !!key}
            disabled={busy}
            maxLength={200}
            autoComplete="new-password"
            value={secret}
            onChange={(e) => setSecret(e.target.value)}
            placeholder="cs_"
          />
        </label>
        {moved && (
          <p className="field-hint">
            A new address counts as a different store. Enter its keys, then
            choose again who can use each tool.
          </p>
        )}
        {!store && (
          <label className="checkbox-label">
            <input
              type="checkbox"
              disabled={busy}
              checked={teamCanRead}
              onChange={(e) => setTeamCanRead(e.target.checked)}
            />
            <span>
              Let the whole team look up products, stock, orders, sales and
              coupons
              <span className="field-hint">
                Changes and customer details stay with administrators.
              </span>
            </span>
          </label>
        )}
        {error && <ErrorBox message={error} />}
        <div className="modal-actions">
          <button
            type="button"
            className="button secondary"
            disabled={busy}
            onClick={onClose}
          >
            Cancel
          </button>
          <button className="button primary" disabled={busy}>
            {busy ? (
              <Spinner label="Checking the store" />
            ) : store ? (
              "Save changes"
            ) : (
              "Connect store"
            )}
          </button>
        </div>
      </form>
    </Modal>
  );
}
