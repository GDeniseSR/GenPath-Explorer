// Cuantas ayudas "?" hay abiertas. El atajo Esc global lo consulta para cerrar solo la ayuda.
let openCount = 0;
export const helpIsOpen = () => openCount > 0;
export const helpOpened = () => {
  openCount++;
};
export const helpClosed = () => {
  openCount = Math.max(0, openCount - 1);
};
