// Aviso de vista parcial: cuando una tabla, lista o grafico no muestra todos los elementos,
// se dice cuantos se ven de cuantos hay y se ofrece un boton para verlos todos.
//   limit   cuantos se muestran en la vista reducida
//   total   cuantos hay en total
//   what    que son ("rutas", "genes", ...)
//   all     true si ya se esta viendo todo
//   onToggle   cambia entre vista reducida y completa
//   note    texto extra opcional (por que se limita)
export default function ShowAll({ limit, total, what, all, onToggle, note }) {
  if (total <= limit) return null;
  return (
    <div className={"trunc" + (all ? " full" : "")} role="status">
      {all ? (
        <span>
          Vista completa: se muestran los <b>{total}</b> {what}.
        </span>
      ) : (
        <span>
          <b>Vista parcial:</b> se muestran {limit} de {total} {what}. Faltan {total - limit}.
        </span>
      )}
      {note && !all && <span className="tnote"> {note}</span>}
      <button type="button" className="ghost tbtn" onClick={onToggle}>
        {all ? "Volver a la vista reducida" : `Ver todo (${total})`}
      </button>
    </div>
  );
}

// Cabecera de lista recortada para listas sencillas (sin tabla): devuelve los elementos a pintar
export const take = (arr, limit, all) => (all ? arr : arr.slice(0, limit));
