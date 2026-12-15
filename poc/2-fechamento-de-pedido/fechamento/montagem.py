from dataclasses import dataclass

from fechamento.banco import BancoPedidos
from fechamento.consumidores import ConsumidorNotaFiscal, ConsumidorNotificacao
from fechamento.mensageria import Mensageria, RelayOutbox
from fechamento.resiliencia import Disjuntor
from fechamento.saga import TOPICO, OrquestradorFechamento
from fechamento.servicos_simulados import ProvedorPagamento, ServicoEstoque


@dataclass
class Sistema:
    banco: BancoPedidos
    estoque: ServicoEstoque
    pagamento: ProvedorPagamento
    saga: OrquestradorFechamento
    mensageria: Mensageria
    relay: RelayOutbox
    fiscal: ConsumidorNotaFiscal
    notificacao: ConsumidorNotificacao


def montar(tempo_aberto_s: float = 1.0) -> Sistema:
    """Precisa rodar dentro de moto.mock_aws()."""
    banco = BancoPedidos()
    estoque = ServicoEstoque({"LIQ-0001": 5, "PAN-0420": 10, "FONE-0099": 1})
    pagamento = ProvedorPagamento()
    saga = OrquestradorFechamento(banco, estoque, pagamento, Disjuntor("provedor-pagamento", 3, tempo_aberto_s))
    msg = Mensageria(TOPICO, [ConsumidorNotaFiscal.fila, ConsumidorNotificacao.fila])
    return Sistema(banco, estoque, pagamento, saga, msg, RelayOutbox(banco, msg), ConsumidorNotaFiscal(msg), ConsumidorNotificacao(msg))


_seq = 0


def pedido(itens=None, valor="349.90", cid=None) -> dict:
    global _seq
    _seq += 1
    pid = f"PED-{_seq:010X}"
    return {
        "pedido_id": pid, "correlation_id": cid or f"corr-{pid}", "cliente_id": "CLI-1001", "canal": "app",
        "itens": itens or [{"sku": "LIQ-0001", "quantidade": 1, "preco_unitario": "349.90"}],
        "valor_total": valor, "endereco_entrega": {"cep": "30130-000", "cidade": "Belo Horizonte", "uf": "MG"},
    }
