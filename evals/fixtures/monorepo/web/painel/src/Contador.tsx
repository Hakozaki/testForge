type Props = { total: number; rotulo?: string };

/** P13: acima de 99 pendências o contador mostra "99+". */
export function Contador({ total, rotulo = "Pendências" }: Props) {
  return (
    <div className="contador">
      <span>{rotulo}</span>
      <img src="/icone.svg" alt="" />
      {total > 99 ? <strong>99+</strong> : <strong>{total}</strong>}
      <p>Atualizado há 5 minutos</p>
    </div>
  );
}
