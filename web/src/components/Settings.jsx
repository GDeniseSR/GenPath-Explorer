import { useCallback, useEffect, useState } from "react";
import { api } from "../api/client.js";
import { useApp } from "../AppContext.jsx";
import Help from "./Help.jsx";
import { providerLabel } from "../lib/messages.js";

// Abre la pantalla de ajustes de la interpretacion (modelos y claves de API).
export function useOpenSettings() {
  const { openModal } = useApp();
  return useCallback(() => openModal(<ModelSettings />, { wide: true }), [openModal]);
}

const NONE = "";
const encodeChoice = (c) => (c ? c.provider + "|" + c.model_id : NONE);

// Selector de modelo de un rol (generador o juez)
function ModelPicker({ title, hint, choice, onChange, providers, models, keys, onRefresh }) {
  const provider = choice ? choice.provider : providers[0];
  const list = (models[provider] && models[provider].list) || [];
  const err = models[provider] && models[provider].error;
  const loading = models[provider] && models[provider].loading;
  const main = list.filter((m) => !m.advanced);
  const adv = list.filter((m) => m.advanced);
  const known = choice && list.some((m) => m.id === choice.model_id);
  const noKey = choice && keys[choice.provider] === false;

  return (
    <div className="field">
      <label>{title}</label>
      <div className="toolbar" style={{ marginBottom: 4 }}>
        <select
          className="mini"
          value={choice ? provider : NONE}
          onChange={(e) => {
            if (e.target.value === NONE) return onChange(null);
            const p = e.target.value;
            const first = models[p] && models[p].list && models[p].list[0];
            onChange({ provider: p, model_id: first ? first.id : "" });
          }}
        >
          <option value={NONE}>Sin modelo</option>
          {providers.map((p) => (
            <option key={p} value={p}>
              {providerLabel(p)}
            </option>
          ))}
        </select>
        <select className="mini" disabled={!choice} value={choice ? choice.model_id : ""} onChange={(e) => onChange({ provider, model_id: e.target.value })}>
          {choice && !known && <option value={choice.model_id}>{choice.model_id || "(elige un modelo)"}{list.length ? " (no disponible)" : " (guardado)"}</option>}
          {main.map((m) => (
            <option key={m.id} value={m.id}>
              {m.name}
            </option>
          ))}
          {adv.length > 0 && (
            <optgroup label="Avanzados">
              {adv.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.name}
                </option>
              ))}
            </optgroup>
          )}
        </select>
        <button className="ghost" disabled={!choice || loading} onClick={() => onRefresh(provider)} title="Volver a pedir la lista de modelos al proveedor">
          {loading ? "Cargando..." : "Actualizar lista"}
        </button>
      </div>
      {!choice && <div className="hint">{hint}</div>}
      {noKey && <div className="warn">Falta la clave de API de {providerLabel(choice.provider)}. Añádela más abajo para poder usar este modelo.</div>}
      {choice && !noKey && err && <div className="errbox">{err}</div>}
    </div>
  );
}

export function ModelSettings() {
  const { explSettings, closeModal, toast } = useApp();
  const [providers, setProviders] = useState([]);
  const [keys, setKeys] = useState({}); // provider -> has_api_key
  const [models, setModels] = useState({}); // provider -> { list, error, loading }
  const [form, setForm] = useState(explSettings.settings);
  const [keyInput, setKeyInput] = useState({});
  const [msg, setMsg] = useState(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!form && explSettings.settings) setForm(explSettings.settings);
  }, [explSettings.settings, form]);

  const loadModels = useCallback(async (provider, refresh) => {
    setModels((m) => ({ ...m, [provider]: { ...(m[provider] || {}), loading: true, error: null } }));
    try {
      const res = await api.getModels(provider, { refresh });
      setModels((m) => ({ ...m, [provider]: { list: res.models, loading: false, error: null } }));
    } catch (e) {
      setModels((m) => ({ ...m, [provider]: { list: [], loading: false, error: e.message } }));
    }
  }, []);

  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const [p, k] = await Promise.all([api.getProviders(), api.getApiKeyStates()]);
        if (!alive) return;
        setProviders(p.providers);
        const map = {};
        k.forEach((x) => (map[x.provider] = x.has_api_key));
        setKeys(map);
        p.providers.forEach((prov) => {
          if (map[prov]) loadModels(prov, false);
        });
      } catch (e) {
        if (alive) setMsg({ kind: "errbox", text: e.message });
      }
    })();
    return () => {
      alive = false;
    };
  }, [loadModels]);

  if (!form)
    return (
      <>
        <h3>Ajustes de la interpretación</h3>
        <p className="small">{explSettings.error ? explSettings.error.message : "Cargando..."}</p>
        <div className="row">
          <button className="ghost" onClick={closeModal}>Cerrar</button>
        </div>
      </>
    );

  const set = (patch) => setForm((f) => ({ ...f, ...patch }));
  const setRole = (role, choice) => {
    const next = { ...form, [role]: choice };
    // el juez necesita un modelo: sin modelo se desactiva
    if (role === "judge" && choice === null) next.use_judge = false;
    setForm(next);
  };

  async function saveKey(provider) {
    const value = (keyInput[provider] || "").trim();
    if (!value) return;
    setBusy(true);
    setMsg(null);
    try {
      await api.putApiKey(provider, value);
      setKeys((k) => ({ ...k, [provider]: true }));
      setKeyInput((k) => ({ ...k, [provider]: "" }));
      await loadModels(provider, true); // el backend vacia su cache al cambiar la clave
      setMsg({ kind: "okbox", text: `Clave de ${providerLabel(provider)} guardada.` });
    } catch (e) {
      setMsg({ kind: "errbox", text: e.message });
    } finally {
      setBusy(false);
    }
  }
  async function removeKey(provider) {
    setBusy(true);
    setMsg(null);
    try {
      await api.deleteApiKey(provider);
      setKeys((k) => ({ ...k, [provider]: false }));
      setModels((m) => ({ ...m, [provider]: { list: [], loading: false, error: null } }));
      setMsg({ kind: "okbox", text: `Clave de ${providerLabel(provider)} eliminada.` });
    } catch (e) {
      setMsg({ kind: "errbox", text: e.message });
    } finally {
      setBusy(false);
    }
  }
  async function save() {
    setBusy(true);
    setMsg(null);
    try {
      const saved = await api.putExplanationSettings({
        generator: form.generator,
        judge: form.judge,
        use_judge: form.use_judge,
        use_fallback: form.use_fallback,
        max_corrections: form.max_corrections,
      });
      explSettings.set(saved);
      toast("Ajustes guardados");
      closeModal();
    } catch (e) {
      setMsg({ kind: "errbox", text: e.message });
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <h3>
        Ajustes de la interpretación
        <Help id="settings" />
      </h3>
      <p className="small">Modelos que redactan y revisan el texto. Las claves de API se guardan en el almacén seguro del sistema, no en la aplicación.</p>

      <ModelPicker
        title="Modelo generador"
        hint="Sin modelo generador no se puede generar la interpretación."
        choice={form.generator}
        onChange={(c) => setRole("generator", c)}
        providers={providers}
        models={models}
        keys={keys}
        onRefresh={(p) => loadModels(p, true)}
      />
      <ModelPicker
        title="Modelo juez"
        hint="Sin juez solo se hacen las comprobaciones automáticas."
        choice={form.judge}
        onChange={(c) => setRole("judge", c)}
        providers={providers}
        models={models}
        keys={keys}
        onRefresh={(p) => loadModels(p, true)}
      />

      <div className="field">
        <label className="chk">
          <input type="checkbox" checked={form.use_judge} disabled={!form.judge} onChange={(e) => set({ use_judge: e.target.checked })} /> Usar el juez para revisar el texto
        </label>
        {!form.judge && <div className="hint">Elige un modelo juez para poder activarlo.</div>}
      </div>
      <div className="field">
        <label className="chk">
          <input type="checkbox" checked={form.use_fallback !== false} onChange={(e) => set({ use_fallback: e.target.checked })} /> Usar un modelo de respaldo si el elegido falla
        </label>
        <div className="hint">Si el proveedor no responde, alcanza su límite de uso o devuelve un formato no válido, se prueba otro modelo (del mismo proveedor o del otro, si tiene clave).</div>
      </div>
      <div className="field">
        <label htmlFor="maxc">Correcciones automáticas como máximo</label>
        <select id="maxc" className="mini" value={form.max_corrections} onChange={(e) => set({ max_corrections: +e.target.value })}>
          {[0, 1, 2].map((n) => (
            <option key={n} value={n}>
              {n}
            </option>
          ))}
        </select>
      </div>

      <div className="field">
        <label>Claves de API</label>
        <div className="warn" style={{ marginTop: 4 }}>
          Los términos de uso de Google exigen utilizar una clave de API de pago con sus modelos (Gemini).
        </div>
        {providers.map((p) => (
          <div key={p} className="toolbar" style={{ marginBottom: 6 }}>
            <b style={{ minWidth: 110 }}>{providerLabel(p)}</b>
            <span className={"pill " + (keys[p] ? "s" : "n")}>{keys[p] ? "clave guardada" : "sin clave"}</span>
            <input
              type="password"
              className="txt"
              style={{ maxWidth: 240 }}
              autoComplete="off"
              placeholder={keys[p] ? "Nueva clave (sustituye a la actual)" : "Pega la clave de API"}
              value={keyInput[p] || ""}
              onChange={(e) => setKeyInput((k) => ({ ...k, [p]: e.target.value }))}
            />
            <button className="ghost" disabled={busy || !(keyInput[p] || "").trim()} onClick={() => saveKey(p)}>
              Guardar clave
            </button>
            <button className="dangerbtn" disabled={busy || !keys[p]} onClick={() => removeKey(p)}>
              Quitar
            </button>
          </div>
        ))}
      </div>

      {msg && <div className={msg.kind}>{msg.text}</div>}
      <div className="row">
        <button className="ghost" onClick={closeModal}>
          Cancelar
        </button>
        <button className="primary" disabled={busy} onClick={save}>
          Guardar ajustes
        </button>
      </div>
    </>
  );
}
