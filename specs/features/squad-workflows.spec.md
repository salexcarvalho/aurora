# Feature — Squad workflows

## Cenário: iniciar workflow

Dado um usuário com `squads.manage`, quando ele inicia uma definição ativa com
um objetivo válido, então o Aurora cria uma run em fila, materializa seus passos
e entrega o ID ao dispatcher.

## Cenário: checkpoint

Dado um passo concluído que exige aprovação, quando o dispatcher encerra o
passo, então a run fica `waiting_approval` e nenhum passo seguinte é iniciado.

## Cenário: retomada

Dada uma run aguardando aprovação, quando o usuário aprova, então a run volta à
fila e continua no próximo passo sem repetir os passos concluídos.

## Cenário: falha

Dada uma falha após o limite de tentativas, então a run fica `error`, registra
um erro sanitizado e pode ser reenfileirada explicitamente.

## Cenário: cancelamento

Dada uma run não terminal, quando o usuário cancela, então ela fica `cancelled`
e não pode ser aprovada ou retomada.
