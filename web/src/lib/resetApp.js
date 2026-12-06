// Limpieza del lado del navegador para "Borrar todos los datos".
// La aplicacion ya no guarda nada importante aqui (todo vive en el backend), pero una version
// anterior pudo dejar claves en localStorage, y la ventana puede conservar copias antiguas de
// los archivos de la interfaz. Se vacia todo y se recarga la pagina sin cache.
export async function wipeBrowserState() {
  try {
    localStorage.clear();
  } catch (e) {
    /* sin almacenamiento */
  }
  try {
    sessionStorage.clear();
  } catch (e) {
    /* sin almacenamiento */
  }
  try {
    if (window.caches && caches.keys) {
      const keys = await caches.keys();
      await Promise.all(keys.map((k) => caches.delete(k)));
    }
  } catch (e) {
    /* sin cache */
  }
  try {
    if (navigator.serviceWorker && navigator.serviceWorker.getRegistrations) {
      const regs = await navigator.serviceWorker.getRegistrations();
      await Promise.all(regs.map((r) => r.unregister()));
    }
  } catch (e) {
    /* sin service workers */
  }
  try {
    if (window.indexedDB && indexedDB.databases) {
      const dbs = await indexedDB.databases();
      await Promise.all(dbs.filter((d) => d && d.name).map((d) => new Promise((res) => {
        const req = indexedDB.deleteDatabase(d.name);
        req.onsuccess = req.onerror = req.onblocked = () => res();
      })));
    }
  } catch (e) {
    /* sin IndexedDB */
  }
}

// Vuelve a cargar la aplicacion desde cero (sin el #... de la vista actual).
export function reloadApp() {
  window.location.replace(window.location.pathname + window.location.search);
}
