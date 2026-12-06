"""Caixa IMAP falsa para testar o gatilho de e-mail sem servidor (UIDs, flags, BODY.PEEK)."""

from __future__ import annotations

from email.message import EmailMessage

NFE_XML = """<nfeProc xmlns="http://www.portalfiscal.inf.br/nfe"><NFe>
<infNFe Id="NFe35261111222333000181550010000012341000012345">
<ide><mod>55</mod><serie>1</serie><nNF>1234</nNF><dhEmi>2026-11-03T10:15:00-03:00</dhEmi>
<tpNF>1</tpNF></ide>
<emit><CNPJ>11222333000181</CNPJ><xNome>Fornecedor Capivara Ltda</xNome></emit>
<dest><CNPJ>00000000000191</CNPJ><xNome>Minha Loja</xNome></dest>
<det nItem="1"><prod><cProd>P1</cProd><xProd>Caneca</xProd><qCom>2</qCom><vUnCom>25</vUnCom>
<vProd>50.00</vProd></prod><imposto/></det>
<total><ICMSTot><vProd>50.00</vProd><vICMS>9.00</vICMS><vNF>50.00</vNF></ICMSTot></total>
</infNFe></NFe><protNFe><infProt><cStat>100</cStat><nProt>1</nProt></infProt></protNFe>
</nfeProc>"""


def mensagem(
    de: str = "nfe@fornecedor.com.br",
    assunto: str = "NF-e 1234",
    anexos: list[tuple[str, bytes]] | None = None,
    texto: str = "Segue a nota.",
) -> bytes:
    msg = EmailMessage()
    msg["From"] = de
    msg["To"] = "compras@minhaloja.com.br"
    msg["Subject"] = assunto
    msg["Date"] = "Tue, 03 Nov 2026 10:20:00 -0300"
    msg.set_content(texto)
    for nome, dados in anexos or []:
        tipo = ("application", "xml") if nome.endswith(".xml") else ("application", "pdf")
        msg.add_attachment(dados, maintype=tipo[0], subtype=tipo[1], filename=nome)
    return msg.as_bytes()


class CaixaIMAP:
    """Uma pasta com mensagens ``{uid: [bytes, flags]}``; guarda quem foi marcado como lido."""

    def __init__(self, mensagens: list[bytes] | None = None, validade: str = "7") -> None:
        self.mensagens: dict[int, list] = {}
        self.validade = validade
        self.somente_leitura = True
        self.conexoes = 0
        for bruto in mensagens or []:
            self.chegar(bruto)

    def chegar(self, bruto: bytes, lido: bool = False) -> int:
        uid = max(self.mensagens, default=0) + 1
        self.mensagens[uid] = [bruto, {"\\Seen"} if lido else set()]
        return uid

    def lidos(self) -> list[int]:
        return sorted(uid for uid, (_, flags) in self.mensagens.items() if "\\Seen" in flags)

    # interface usada pelo Cloud -------------------------------------------------
    def conectar(self, _credencial):
        self.conexoes += 1
        return self

    def select(self, _pasta, readonly=True):
        self.somente_leitura = readonly
        return "OK", [str(len(self.mensagens)).encode()]

    def response(self, nome):
        return nome, [self.validade.encode()]

    def uid(self, comando, *args):
        if comando == "search":
            criterio = args[-1]
            uids = sorted(self.mensagens)
            if criterio == "UNSEEN":
                uids = [u for u in uids if "\\Seen" not in self.mensagens[u][1]]
            elif criterio.startswith("UID "):
                inicio = int(criterio.split()[1].split(":")[0])
                acima = [u for u in uids if u >= inicio]
                uids = acima or uids[-1:]  # como no IMAP real: n:* sempre traz o último
            return "OK", [" ".join(map(str, uids)).encode()]
        if comando == "fetch":
            uid, partes = int(args[0]), args[1]
            bruto, flags = self.mensagens[uid]
            if "PEEK" not in partes and not self.somente_leitura:
                flags.add("\\Seen")
            return "OK", [(f"{uid} (BODY[] {{{len(bruto)}}}".encode(), bruto), b")"]
        if comando == "store":
            assert not self.somente_leitura, "STORE numa pasta aberta só para leitura"
            self.mensagens[int(args[0])][1].add("\\Seen")
            return "OK", []
        raise AssertionError(f"comando IMAP inesperado: {comando}")

    def logout(self):
        return "BYE", []
