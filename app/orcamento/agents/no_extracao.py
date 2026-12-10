import os
import pickle
import numpy as np
import json
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from app.orcamento.estado_orcamento import AgentState
from app.configs.confgLang import (
    extraction_llm,
    embeddings_model,
    repo,
    ARQUIVO_VINCULO_PRODUTOS_CACHE, ARQUIVO_CONTROLE_VINCULO_CACHE
)
from app.utils.logger import logger


# Similaridade mínima para permitir a substituição da descrição.
LIMITE_CONFIANCA_CEREBRO = 0.88


async def carregar_ou_criar_cache_cerebro(forcar_atualizacao=False):

    agora = datetime.now(ZoneInfo("America/Sao_Paulo"))

    # Identifica qual atualização do dia deve estar disponível.
    if agora.hour >= 12:
        horario_atualizacao = "12:00"
        data_atualizacao = agora.strftime("%Y-%m-%d")

    elif agora.hour >= 7:
        horario_atualizacao = "07:00"
        data_atualizacao = agora.strftime("%Y-%m-%d")

    else:
        horario_atualizacao = "12:00"
        data_atualizacao = (agora - timedelta(days=1)).strftime("%Y-%m-%d")

    controle_atual = f"{data_atualizacao}|{horario_atualizacao}"

    atualizar = forcar_atualizacao

    # Validação da existência dos arquivos.
    if not os.path.exists(ARQUIVO_VINCULO_PRODUTOS_CACHE):
        atualizar = True

    elif not os.path.exists(ARQUIVO_CONTROLE_VINCULO_CACHE):
        atualizar = True

    else:
        with open(ARQUIVO_CONTROLE_VINCULO_CACHE, "r") as arquivo:
            ultimo_controle = arquivo.read().strip()

        if ultimo_controle != controle_atual:
            atualizar = True

    # Se os arquivos estão atualizados, carrega o cache existente.
    if not atualizar:

        with open(ARQUIVO_VINCULO_PRODUTOS_CACHE, "rb") as arquivo:
            cache = pickle.load(arquivo)

        logger.info(
            f"🧠 Cache do cérebro carregado: {len(cache)} vínculos."
        )

        return cache

    logger.info(
        f"🧠 Atualizando embeddings do cérebro | "
        f"Data: {data_atualizacao} | Horário: {horario_atualizacao}"
    )

    vinculos = await repo.buscar_vinculos_produtos()

    cache_cerebro = []
    tamanho_lote = 500

    logger.info(
        f"🧠 Gerando embeddings para {len(vinculos)} vínculos..."
    )

    for inicio in range(0, len(vinculos), tamanho_lote):

        lote = vinculos[inicio:inicio + tamanho_lote]

        descricoes = [
            str(item["TX_SOLICITADO"]).strip()
            for item in lote
        ]

        vetores = await embeddings_model.aembed_documents(descricoes)

        for item, vetor in zip(lote, vetores):

            cache_cerebro.append({
                "cd_index": item["CD_INDEX"],
                "cpro": item["CD_PRODUTO"],
                "ccli": item["CD_PESSOA"],
                "tx_solicitado": item["TX_SOLICITADO"],
                "tx_escolhido": item["TX_ESCOLHIDO"],
                "qtde_selecionada": item["NR_QTDE_SELECIONADA"],
                "vetor": np.array(vetor, dtype=np.float32)
            })

        logger.info(
            f"🧠 Embeddings processados: "
            f"{min(inicio + tamanho_lote, len(vinculos))}"
            f"/{len(vinculos)}"
        )

    diretorio = os.path.dirname(ARQUIVO_VINCULO_PRODUTOS_CACHE) or "."
    os.makedirs(diretorio, exist_ok=True)

    diretorio_controle = os.path.dirname(ARQUIVO_CONTROLE_VINCULO_CACHE) or "."
    os.makedirs(diretorio_controle, exist_ok=True)

    # Salva o cache temporariamente para evitar corromper o anterior.
    arquivo_temporario = ARQUIVO_VINCULO_PRODUTOS_CACHE + ".tmp"

    with open(arquivo_temporario, "wb") as arquivo:
        pickle.dump(cache_cerebro, arquivo)

    os.replace(
        arquivo_temporario,
        ARQUIVO_VINCULO_PRODUTOS_CACHE
    )

    # Registra data e horário somente após concluir a geração.
    with open(ARQUIVO_CONTROLE_VINCULO_CACHE, "w") as arquivo:
        arquivo.write(controle_atual)

    logger.info(
        f"🧠 Cache atualizado com {len(cache_cerebro)} vínculos. "
        f"Controle: {controle_atual}"
    )

    return cache_cerebro


async def validar_descricao_com_cerebro(
    descricao: str,
    ccli: int,
    cache_cerebro: list
):
    """
    Procura uma descrição semelhante nos vínculos do cliente.
    Retorna o vínculo mais próximo, se atingir a confiança mínima.
    """

    if not descricao or not cache_cerebro:
        return None

    # Inicialmente, trabalhamos somente com vínculos do próprio cliente.
    vinculos_cliente = [
        item for item in cache_cerebro
        if item["ccli"] is not None
        and int(item["ccli"]) == int(ccli)
        and item.get("tx_escolhido")
    ]

    # logger.info(
    # f"🧠 FILTRO | Cliente recebido: {ccli} | "
    # f"Total no cache: {len(cache_cerebro)} | "
    # f"Vínculos encontrados para cliente: {len(vinculos_cliente)}")

    if not vinculos_cliente:
        return None

    vetor_consulta = np.array(
        await embeddings_model.aembed_query(descricao),
        dtype=np.float32
    )

    vetores = np.vstack([
        item["vetor"] for item in vinculos_cliente
    ])

    # Similaridade de cosseno.
    norma_consulta = np.linalg.norm(vetor_consulta)
    normas_vetores = np.linalg.norm(vetores, axis=1)

    similaridades = np.dot(vetores, vetor_consulta) / (
        normas_vetores * norma_consulta + 1e-10
    )

    melhor_indice = int(np.argmax(similaridades))
    melhor_similaridade = float(similaridades[melhor_indice])
    

    melhor_vinculo = vinculos_cliente[melhor_indice]

    if melhor_similaridade < LIMITE_CONFIANCA_CEREBRO:
        return None

    # logger.info(
    # f"🧠 VÍNCULO APROVADO | "
    # f"Descrição recebida: '{descricao}' | "
    # f"Descrição selecionada: '{melhor_vinculo['tx_escolhido']}' | "
    # f"CPro: {melhor_vinculo['cpro']} | "
    # f"Similaridade: {melhor_similaridade:.4f}")

    return {
    "cpro": int(melhor_vinculo["cpro"]),
    "descricao_solicitada": melhor_vinculo["tx_solicitado"],
    "descricao_escolhida": melhor_vinculo["tx_escolhido"],
    "similaridade": float(melhor_similaridade),
    "cd_index": int(melhor_vinculo["cd_index"])
}


async def extraction_node(state: AgentState):
    """Passo 1: Extrai, valida e corrige as descrições dos produtos."""

    logger.info(
        "🤖 [AGENTE] Iniciando leitura e estruturação do pedido bruto..."
    )

    prompt = f"""
        Você é um extrator inteligente de pedidos de compra B2B.

        O conteúdo recebido pode conter:
        - texto digitado pelo cliente
        - conteúdo OCR de PDF
        - planilhas Excel
        - tabelas
        - listas de produtos
        - textos administrativos
        - cabeçalhos
        - rodapés
        - telefones
        - emails
        - CNPJ
        - assinaturas

        Sua tarefa é:

        1. Identificar TODOS os produtos solicitados
        2. Extrair a quantidade correta de cada item
        3. Unificar itens vindos do TEXTO + ARQUIVO
        4. Ignorar informações administrativas
        5. Ignorar telefones, emails, endereços, CNPJ e cabeçalhos
        6. Considerar linhas de tabelas e planilhas como produtos válidos
        7. NÃO ignorar produtos apenas porque estão abaixo do primeiro bloco de texto
        8. Retornar SOMENTE produtos realmente solicitados
        9. Arquivo morto é um produto

        Regras importantes:
        - Medidas como 500ml, 5kg, 200m, 180ml fazem parte da descrição
        - Quantidades pedidas normalmente aparecem como:
          10, 10un, 10 unidades, 4 pacotes, 2 caixas
        - Se existir nome + número em linha de tabela, considere como item válido
        - Remova duplicidades
        - Não invente produtos
        - Quando a quantidade não estiver explicitamente informada, considere quantidade = 1.
        - Nunca utilize códigos internos, códigos de barras, SKU, EAN ou números de referência como quantidade.
        - Em tabelas ou planilhas, identifique corretamente qual coluna representa a quantidade antes de extrair os itens.

        PEDIDO COMPLETO:
        {state['raw_request']}
    """

    res = await extraction_llm.ainvoke(prompt)

    pending = [
        {
            "name": m.product_name,
            "quantity": m.quantidade,
            "name_original": m.product_name
        }
        for m in res.items
    ]

    # logger.info("📋 ========== PRODUTOS EXTRAÍDOS PELO LLM ==========")

    # for indice, item in enumerate(pending, start=1):
    #     logger.info(
    #         f"📋 EXTRAÇÃO | Item: {indice} | "
    #         f"Descrição: '{item['name']}' | "
    #         f"Quantidade: {item['quantity']}"
    #     )

    # logger.info("📋 =================================================")

    logger.info(f"🤖 [AGENTE] {len(pending)} produtos extraídos.")

    # =====================================================
    # CÉREBRO DE VINCULAÇÃO
    # =====================================================

    try:

        cache_cerebro = await carregar_ou_criar_cache_cerebro()

        total_corrigidos = 0

        for item in pending:

            vinculo = await validar_descricao_com_cerebro(
                descricao=item["name"],
                ccli=state["customer_id"],
                cache_cerebro=cache_cerebro
            )

            if vinculo:

                descricao_anterior = item["name"]

                item["name"] = vinculo["descricao_escolhida"]

                # logger.info(
                #         f"✅ SUBSTITUIÇÃO REALIZADA | "
                #         f"Original: '{descricao_anterior}' | "
                #         f"Selecionada: '{item['name']}' | "
                #         f"CPro: {vinculo['cpro']} | "
                #         f"Similaridade: {vinculo['similaridade']:.4f}")

                item["cerebro"] = {
                    "encontrado": True,
                    "cpro": vinculo["cpro"],
                    "similaridade": vinculo["similaridade"],
                    "cd_index": vinculo["cd_index"],
                    "descricao_anterior": descricao_anterior,
                    "descricao_vinculada": vinculo["descricao_escolhida"]
                }

                total_corrigidos += 1

                # logger.info(
                #     f"🧠 Vínculo encontrado: "
                #     f"'{descricao_anterior}' -> "
                #     f"'{vinculo['descricao_escolhida']}' "
                #     f"| CPro: {vinculo['cpro']} "
                #     f"| Similaridade: {vinculo['similaridade']:.4f}"
                # )

            else:

                item["cerebro"] = {
                    "encontrado": False
                }

                # logger.warning(
                #     f"❌ SEM VINCULAÇÃO | "
                #     f"Descrição mantida: '{item['name']}'"
                # )

        # logger.info(
        #     f"🧠 Cérebro finalizado: "
        #     f"{total_corrigidos}/{len(pending)} descrições corrigidas."
        # )

    except Exception as erro:

        logger.exception(
            f"🧠 Erro ao executar cérebro de vinculação: {erro}"
        )

        # O erro do cérebro não deve impedir a interpretação do orçamento.
        for item in pending:
            item.setdefault("cerebro", {"encontrado": False})

    # =====================================================
    # BUSCA DE HISTÓRICO E CONTRATO
    # =====================================================

    history = await repo.buscar_historico_produtos(
        state["customer_id"],
        state["cemp"]
    )

    contract = await repo.buscar_produtos_contrato(
        state["customer_id"],
        state["cemp"]
    )

    json_pendentes = json.dumps(
        pending,
        ensure_ascii=False,
        separators=(",", ":"),
        default=str
    )
    # logger.info(
    #     f"🤖 [AGENTE] Pedido estruturado: {json_pendentes}"
    # )

    return {
        "pending_items": pending,
        "history_pool": history,
        "contract_pool": contract,
        "final_results": []
    }