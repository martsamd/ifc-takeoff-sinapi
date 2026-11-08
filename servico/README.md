# Serviço de orçamento a partir de IFC

Cliente sobe o modelo, recebe o orçamento em PDF. Sem instalar nada, sem falar
com você, sem Python no meio.

## Rodar

```bash
cd C:\Users\amdre\Dev\bim_orcamento
python servico/app.py
# abre http://127.0.0.1:8000
```

Ou, em modo servidor com log:

```bash
python -m uvicorn servico.app:app --host 127.0.0.1 --port 8000 > servico/server.log 2>&1
```

## Testar sem navegador

```bash
curl -X POST http://127.0.0.1:8000/orcamento \
  -F "arquivo=@casa_completa.ifc" -F "bdi=25" -o orcamento.pdf
```

## O que ele faz

1. Recebe o `.ifc` (IFC2x3 ou IFC4)
2. Extrai quantitativos com `ifcopenshell` — volume de concreto, área de forma,
   alvenaria, contagem de esquadrias
3. Aplica as composições SINAPI SP de `composicoes.csv`
4. Gera PDF com itens, custo direto, BDI e total
5. Devolve o arquivo para o cliente baixar

## O que ele NÃO faz (de propósito)

- **Login, pagamento, histórico** — entra quando existir cliente pagando
- **Fila ou processamento assíncrono** — o orçamento sai em 2 segundos
- **Banco de dados** — cada requisição é independente
- **Validação de modelo** — modelo sem elementos mapeados volta erro 422 explicando

## Erros tratados

| Situação | Resposta |
|---|---|
| Arquivo que não é `.ifc` | 400 "Envie um arquivo .ifc" |
| IFC corrompido ou ilegível | 400 com o motivo |
| IFC sem elementos mapeados | 422 pedindo modelo com paredes/lajes/pilares |

## Antes de cobrar de verdade

1. **Hospedar** — hoje roda só na sua máquina. Um servidor de US$ 5–10/mês
   (Hetzner, Fly.io) resolve; precisa do `ifcopenshell` instalado lá.
2. **Preço fechado** — por projeto, não por hora. Sugestão: US$ 49 para modelo
   até 100 elementos, US$ 99 acima.
3. **Pagamento** — Stripe ou Hotmart/Kiwify em BRL; ou PIX direto no começo.
4. **Limite de uso** — sem isso, alguém envia um modelo de 500 MB e derruba o serviço.
5. **Termo em uma linha** na tela: orçamento preliminar, não substitui projeto executivo.

## Estrutura

```
servico/
  app.py            FastAPI: form + endpoint + geração do PDF
  server.log        log do servidor
  trabalho/         arquivos enviados por requisição (limpar de vez em quando)
  orcamento_casa.pdf  exemplo gerado
```

Reaproveita o motor de `C:\Users\amdre\Dev\bim_orcamento`:
`extrator.py` (IFC → quantidades) e `orcamento.py` (quantidades + SINAPI → custo).
