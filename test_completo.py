"""Fluxo completo: projeto do Dub → roteiro → vozes → interpretação → mixagem.

Usa um projeto do Dub artificial e um sintetizador simulado. Não ouve nada.
"""
import contextlib
import itertools
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

import completo
import dub
import motor


def som(ms, hz=210, nivel=.15):
    t = np.arange(round(ms * motor.SR / 1000)) / motor.SR
    return (nivel * np.sin(2 * np.pi * hz * t)).astype("f")


def silencio(ms):
    return np.zeros(round(ms * motor.SR / 1000), dtype="f")


class ProjetoFalso(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.raiz = Path(self.tmp.name)
        self.projeto = self.raiz / "projeto"
        (self.projeto / "audio_cache").mkdir(parents=True)
        # Voz original: três falas de 1 s, em 1 s, 3 s e 5,2 s.
        guia = np.concatenate([silencio(1000), som(1000), silencio(1000), som(1000, 140),
                               silencio(1200), som(1000), silencio(1800)])
        motor.salvar(self.projeto / "voz.wav", guia)
        motor.salvar(self.projeto / "fundo.wav", som(8000, 90, .05))
        falas = []
        for n, (ini, fim, quem, texto, ms) in enumerate([
                (1.0, 2.0, "C1", "Tudo bem?", 900), (3.0, 4.0, "C2", "Tudo certo.", 950),
                (5.2, 6.2, "C1", "Então vamos embora daqui agora.", 1500)]):
            h = f"h{n}"
            motor.salvar(self.projeto / "audio_cache" / f"{h}.wav", som(ms, 180 + 40 * n))
            falas.append(dict(segment_id=f"SEG_{n+1:04}", character_id=quem, start=ini, end=fim,
                              source_text="x", target_text=texto, audio_hash=h, kind="speech",
                              pending_audio=False, overlapped=False, speaker_status="confirmed"))
        self.gravar("segments.json", falas)
        self.gravar("characters.json", [dict(character_id="C1", name="Lucia"),
                                         dict(character_id="C2", name="Seu Zé")])
        self.gravar("project.json", dict(separated=True, voice_path="voz.wav",
                                          background_path="fundo.wav", video="/nao/existe.mp4"))

    def tearDown(self):
        self.tmp.cleanup()

    def gravar(self, nome, obj):
        (self.projeto / nome).write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")

    def rodar(self, *opcoes, tomada=None, notas=None, saida="saida", intensas=False):
        saida = self.raiz / saida
        # A prova das vozes de referência fica de fora: ela gastaria as notas simuladas.
        a = completo.parser().parse_args([str(self.projeto), str(saida), "--sem-prova", "--sem-alinhamento", *map(str, opcoes)])
        self.chamadas = []

        def gerar(texto, ref, expressao, destino, seed, estilo=None):
            self.chamadas.append(dict(texto=texto, ref=Path(ref).name, estilo=estilo is not None))
            x = (tomada or (lambda t: som(800)))(texto)
            motor.salvar(destino, x)
            return x
        with contextlib.ExitStack() as pilha:
            falso = pilha.enter_context(patch("neural_onnx.NeuralOnnx"))
            pilha.enter_context(patch("completo.modelo_pronto", return_value=True))
            if notas:
                # Reconhecedor simulado: uma nota por tomada, na ordem em que foram geradas.
                fila = itertools.chain(notas, itertools.repeat(1.))
                ouvinte = pilha.enter_context(patch("conferir.Conferente"))
                ouvinte.return_value.conferir.side_effect = lambda x, texto: (next(fila), "ouvido")
                pilha.enter_context(patch("completo.conferencia", return_value=self.raiz))
            if intensas:
                # Trata todas as falas como intensas: referência emocional e guia do ator.
                pilha.enter_context(patch("completo.INTENSA", 0))
            tela = pilha.enter_context(contextlib.redirect_stdout(io.StringIO()))
            falso.return_value.gerar.side_effect = gerar
            # Vetor de locutor simulado: a voz grave aponta para um lado, a aguda para o outro.
            falso.return_value.identidade.side_effect = lambda x: (
                np.array([.2, .98]) if np.argmax(np.abs(np.fft.rfft(x[:4800]))) * motor.SR / 4800 < 170
                else np.array([.98, .2]))
            codigo = completo.rodar(a)
        return codigo, saida, tela.getvalue()

    def test_roteiro_usa_nomes_e_estica_a_janela_sobre_o_silencio(self):
        _, _, falas, nomes = completo.ler_projeto(self.projeto)
        self.assertEqual(nomes, {"C1": "Lucia", "C2": "Seu_Z"})
        linhas = completo.montar_roteiro(self.projeto, falas, nomes)
        self.assertEqual([l["character_id"] for l in linhas], ["Lucia", "Seu_Z", "Lucia"])
        # 1 s de silêncio depois da primeira: avança os 0,3 s permitidos.
        self.assertAlmostEqual(linhas[0]["end"], 2.3)
        self.assertAlmostEqual(linhas[2]["end"], 6.5)
        self.assertTrue(all(Path(l["audio_reserva"]).is_file() for l in linhas))
        # Colada na seguinte: para 0,08 s antes dela.
        falas[1]["start"] = 2.3
        linhas = completo.montar_roteiro(self.projeto, falas, nomes)
        self.assertAlmostEqual(linhas[0]["end"], 2.22)

    def test_direcao_integrada_preserva_interrupcao_e_personagem(self):
        _, _, falas, _ = completo.ler_projeto(self.projeto)
        falas[0]["source_text"] = "Why? Crazy?"
        self.gravar("segments.json", falas)
        self.gravar("direcao.json", {"SEG_0001": [
            dict(ingles="Why?", texto="Por quê?", inicio=1., fim=1.8, personagem="C2"),
            dict(ingles="Crazy?", texto="Maluca?", inicio=4.2, fim=5.0, estilo="tenso")]})
        _, pasta, _ = self.rodar("--direcao", self.projeto/"direcao.json", "--tomadas", 1,
                                 tomada=lambda t: som(560))
        plano = dub.json_ler(pasta/"roteiro.json")
        self.assertEqual([l["start"] for l in plano if l.get("direcao")], [1., 4.2])
        self.assertEqual(plano[0]["character_id"], plano[1]["character_id"])
        self.assertEqual(plano[2]["estilo"], "tenso")
        self.assertEqual(dub.json_ler(pasta/"resumo.json")["direcao_manual"], ["SEG_0001", "SEG_0001_p2"])

    def test_fala_que_nao_cabe_pega_o_tempo_que_sobra_na_vizinha_colada(self):
        linhas = [dict(segment_id="A", start=0.0, end=4.0, target_text="a"),
                  dict(segment_id="B", start=4.0, end=4.3, target_text="b"),   # precisa de 0,6
                  dict(segment_id="C", start=4.3, end=5.0, target_text="c"),   # precisa de 1,5, sem vizinha com sobra
                  dict(segment_id="D", start=9.0, end=9.3, target_text="d")]   # longe de todas
        pede = {"A": 2.5, "B": .6, "C": 1.5, "D": .9}
        mudou = completo.redistribuir(linhas, precisa=lambda l: pede[l["segment_id"]])
        a, b, c, d = linhas
        # B ganha 0,3 s de A, que tinha 1,5 s sobrando; começa 0,3 s antes.
        self.assertAlmostEqual(a["end"], 3.7)
        self.assertAlmostEqual(b["start"], 3.7)
        self.assertAlmostEqual(b["end"] - b["start"], .6)
        # C não tem de quem pegar: B ficou exata. D está isolada.
        self.assertEqual((c["start"], c["end"], d["start"], d["end"]), (4.3, 5.0, 9.0, 9.3))
        self.assertEqual(mudou, 2)
        self.assertEqual((b["guia_inicio"], b["guia_fim"]), (4.0, 4.3))
        self.assertEqual((a["guia_inicio"], a["guia_fim"]), (0.0, 4.0))
        self.assertNotIn("guia_inicio", c)
        # Ninguém se afasta mais que o limite de onde o ator começou.
        linhas = [dict(segment_id="A", start=0.0, end=6.0, target_text="a"),
                  dict(segment_id="B", start=6.0, end=6.2, target_text="b")]
        completo.redistribuir(linhas, precisa=lambda l: {"A": 1.0, "B": 3.0}[l["segment_id"]])
        self.assertAlmostEqual(linhas[1]["start"], 5.2)

    def test_trecho_e_falas_sem_texto(self):
        _, _, falas, nomes = completo.ler_projeto(self.projeto)
        falas[1]["target_text"] = "  "
        linhas = completo.montar_roteiro(self.projeto, falas, nomes, de=2.5, ate=7)
        self.assertEqual([l["segment_id"] for l in linhas], ["SEG_0003"])

    def test_referencia_sintetica_curta_preserva_o_personagem(self):
        _, _, falas, nomes = completo.ler_projeto(self.projeto)
        linhas = completo.montar_roteiro(self.projeto, falas, nomes)
        mapa, avisos = completo.montar_referencias(linhas, self.raiz / "v" / "vozes")
        # Lucia tem 0,9 + 1,5 s; Seu Zé só 0,95 s, abaixo do mínimo de 1,2 s.
        self.assertEqual(mapa["Lucia"], "vozes/Lucia.wav")
        self.assertEqual(mapa["Seu_Z"], "vozes/Seu_Z.wav")
        self.assertGreaterEqual(len(motor.ler(self.raiz / "v" / mapa["Seu_Z"])), motor.SR)
        self.assertEqual(len(avisos), 1)
        x = motor.ler(self.raiz / "v" / "vozes" / "Lucia.wav")
        self.assertTrue(1.2 * motor.SR <= len(x) <= 15 * motor.SR)

    def test_reserva_busca_mesmo_voice_id_antes_de_emprestar(self):
        _, _, falas, nomes = completo.ler_projeto(self.projeto)
        linhas = completo.montar_roteiro(self.projeto, falas, nomes)
        linhas += [dict(character_id="Outro"), dict(character_id="Terceiro")]
        elenco = {c: dict(voice_id=v, gender=g) for c, v, g in
                  [("Lucia", "v1", "female"), ("Seu_Z", "v2", "male"),
                   ("Outro", "v2", "male"), ("Terceiro", "v3", "male")]}
        emergencias = set()
        mapa, _ = completo.montar_referencias(linhas, self.raiz / "v" / "vozes", elenco, emergencias)
        self.assertEqual(mapa["Outro"], mapa["Seu_Z"])
        self.assertEqual(mapa["Terceiro"], mapa["Seu_Z"])
        self.assertEqual(emergencias, {"Terceiro"})

    def test_fala_curta_mantem_audio_proprio_sem_repetir(self):
        p = self.projeto / "audio_cache" / "curto.wav"
        motor.salvar(p, som(600))
        pasta = self.raiz / "v" / "vozes"
        completo.montar_referencias([dict(character_id="Figurante", audio_reserva=p)], pasta)
        x = motor.ler(pasta / "Figurante.wav")
        self.assertEqual(len(x), motor.SR)
        self.assertLess(motor.rms(x[round(.65 * motor.SR):]), .0001)

    def test_reconfere_apos_acelerar_sem_apagar_nota_bruta(self):
        codigo, saida, _ = self.rodar("--de", 5, "--sem-replanejar", "--tomadas", 1,
                                      "--aceleracao-maxima", 1.2, tomada=lambda t: som(1150), notas=[1., .2])
        self.assertEqual(codigo, 0)
        r = json.loads((saida / "relatorio.json").read_text(encoding="utf-8"))[0]
        self.assertEqual((r["palavras"], r["palavras_finais"]), (1., .2))
        dados = json.loads((saida / "resumo.json").read_text(encoding="utf-8"))
        self.assertEqual(dados["triagem"]["fila"][0]["prioridade"], "P0")
        md = (saida / "relatorio.md").read_text(encoding="utf-8")
        self.assertIn("100% | 20%", md)
        self.assertIn("Ordem de escuta", md)

    def test_fala_incerta_nao_guia_outras_tomadas(self):
        falas = json.loads((self.projeto / "segments.json").read_text(encoding="utf-8"))
        falas[0]["speaker_status"] = "uncertain"
        self.gravar("segments.json", falas)
        _, saida, _ = self.rodar("--revisar")
        roteiro = json.loads((saida / "roteiro.json").read_text(encoding="utf-8"))
        self.assertFalse(roteiro[0]["guia_de_voz"])
        self.assertEqual(roteiro[0]["guias_recusadas"], ["SEG_0001"])

    def test_fluxo_inteiro_sem_video_gera_mixagem_legenda_e_resumo(self):
        codigo, saida, tela = self.rodar("--tomadas", 1, intensas=True)
        self.assertEqual(codigo, 0, tela)
        resumo = json.loads((saida / "resumo.json").read_text(encoding="utf-8"))
        self.assertEqual((resumo["falas"], resumo["dubladas"], resumo["interpretadas"]), (3, 3, 3))
        self.assertEqual(resumo["entonacao_guiada"], 3)
        self.assertTrue(all(c["estilo"] for c in self.chamadas))
        # Lucia tem 2 s de fala limpa no original: a voz dela vem do vídeo.
        # Seu Zé tem 1 s: fica com a voz do Dub.
        self.assertEqual({c["ref"] for c in self.chamadas}, {"Lucia.natural.wav", "Seu_Z.wav"})
        self.assertIn("usa a voz do Dub", tela)
        # A mixagem tem a duração do fundo e contém voz e fundo.
        mix = motor.ler(saida / "dublagem.wav")
        self.assertAlmostEqual(len(mix) / motor.SR, 8.0, delta=.05)
        self.assertGreater(motor.rms(mix[round(1.1*motor.SR):round(1.7*motor.SR)]),
                           2 * motor.rms(mix[round(7.2*motor.SR):round(7.8*motor.SR)]))
        self.assertGreater(motor.rms(mix[round(7.2*motor.SR):round(7.8*motor.SR)]), .01)
        srt = (saida / "dublado.pt-BR.srt").read_text(encoding="utf-8")
        self.assertIn("00:00:01,000 --> 00:00:02,300\nTudo bem?", srt)
        # O projeto do Dub fica como estava.
        self.assertEqual(sorted(p.name for p in self.projeto.iterdir()),
                         ["audio_cache", "characters.json", "fundo.wav", "project.json", "segments.json", "voz.wav"])

    def test_fala_um_pouco_longa_acelera_para_terminar_com_a_boca(self):
        # 1,15 s de fala para 1 s de voz original: acelera a 1,15× e termina junto com o ator,
        # em vez de avançar sobre o silêncio em velocidade normal.
        codigo, saida, _ = self.rodar("--sem-replanejar", "--tomadas", 1, "--aceleracao-maxima", 1.2, tomada=lambda t: som(1150))
        self.assertEqual(codigo, 0)
        r = json.loads((saida / "relatorio.json").read_text(encoding="utf-8"))
        self.assertFalse(any("Usa o silêncio" in a for x in r for a in x["avisos"]))
        self.assertTrue(all(1.1 < x["taxa"] <= 1.2 for x in r))

    def test_fala_longa_so_entao_usa_o_silencio(self):
        # 1,25 s não cabem em 1 s nem a 1,2×. Com os 0,3 s de silêncio depois, cabem sem acelerar.
        codigo, saida, _ = self.rodar("--tomadas", 1, tomada=lambda t: som(1250))
        self.assertEqual(codigo, 0)
        r = json.loads((saida / "relatorio.json").read_text(encoding="utf-8"))
        self.assertTrue(all(any("Usa o silêncio" in a for a in x["avisos"]) for x in r))
        self.assertTrue(all(x["taxa"] == 1 for x in r))

    def test_quando_a_interpretada_nao_cabe_entra_a_voz_do_dub(self):
        # 4 s não cabem em 1,6 s nem a 1,2×. A reserva de 0,9 s cabe.
        codigo, saida, _ = self.rodar("--tomadas", 1, "--ate", 2.5, "--vozes-do-dub", tomada=lambda t: som(4000))
        self.assertEqual(codigo, 0)
        resumo = json.loads((saida / "resumo.json").read_text(encoding="utf-8"))
        self.assertEqual((resumo["dubladas"], resumo["interpretadas"], resumo["voz_de_reserva"]), (1, 0, 1))
        r = json.loads((saida / "relatorio.json").read_text(encoding="utf-8"))[0]
        self.assertEqual(r["tomada"], "reserva")
        self.assertFalse(r["entonacao_guiada"])

    def test_entre_duas_tomadas_fica_a_que_diz_o_texto(self):
        codigo, saida, _ = self.rodar("--de", 5, notas=[.2, 1.])
        self.assertEqual(codigo, 0)
        r = json.loads((saida / "relatorio.json").read_text(encoding="utf-8"))[0]
        self.assertEqual((r["tomada"], r["palavras"]), ("SEG_0003_t2", 1.))
        self.assertEqual(len(self.chamadas), 2)

    def test_pronuncia_ruim_tenta_outra_configuracao(self):
        # As duas tomadas guiadas pelo ator saem com a nota abaixo de 0,5: rejeitadas.
        # A leva seguinte, sem a guia, traz uma aprovada.
        codigo, saida, _ = self.rodar("--de", 5, notas=[.2, .3, .95, .4], intensas=True)
        self.assertEqual(codigo, 0)
        r = json.loads((saida / "relatorio.json").read_text(encoding="utf-8"))[0]
        self.assertEqual((r["tomada"], r["faixa"], r["configuracoes_tentadas"]), ("SEG_0003_t3", "aprovada", 2))
        self.assertEqual([c["estilo"] for c in self.chamadas], [True, True, False, False])
        self.assertEqual(r["tomadas"]["SEG_0003_t1"]["palavras"], .2)

    def test_nota_media_so_vale_depois_de_comparar_com_outra_configuracao(self):
        # 0,8 na primeira leva não basta para parar; depois da segunda, sem nada melhor, ela fica.
        codigo, saida, _ = self.rodar("--de", 5, "--tomadas", 1, notas=[.8, .6, .3, .2], intensas=True)
        r = json.loads((saida / "relatorio.json").read_text(encoding="utf-8"))[0]
        self.assertEqual((r["tomada"], r["faixa"]), ("SEG_0003_t1", "comparada"))
        self.assertEqual(len(self.chamadas), 2)

    def test_tomada_aprovada_encerra_a_busca(self):
        codigo, saida, _ = self.rodar("--de", 5, notas=[.95, .2], intensas=True)
        self.assertEqual(len(self.chamadas), 2)
        r = json.loads((saida / "relatorio.json").read_text(encoding="utf-8"))[0]
        self.assertEqual((r["tomada"], r["configuracoes_tentadas"]), ("SEG_0003_t1", 1))

    def test_se_todas_erram_o_texto_entra_a_voz_do_dub(self):
        codigo, saida, _ = self.rodar("--sem-replanejar", "--de", 5, "--vozes-do-dub", "--aceleracao-maxima", 1.2, notas=[.2, .3, .1] + [.1] * 12)
        self.assertEqual(codigo, 0)
        resumo = json.loads((saida / "resumo.json").read_text(encoding="utf-8"))
        self.assertEqual((resumo["voz_de_reserva"], resumo["palavras_em_duvida"]), (1, []))
        self.assertEqual(resumo["palavras_em_duvida_apos_ajustes"], ["SEG_0003"])
        self.assertEqual(resumo["triagem"]["fila"][0]["prioridade"], "P0")

    def test_sem_reserva_a_fala_em_duvida_entra_com_aviso(self):
        # A voz do Dub para esta fala tem 4 s: não cabe, então não serve de reserva.
        motor.salvar(self.projeto / "audio_cache" / "h2.wav", som(4000))
        # Nenhuma tomada passa de 0,75 em nenhuma configuração; a melhor tem 0,6.
        codigo, saida, _ = self.rodar("--de", 5, notas=[.2, .3, .6, .2] + [.2] * 12)
        resumo = json.loads((saida / "resumo.json").read_text(encoding="utf-8"))
        self.assertEqual(resumo["palavras_em_duvida"], ["SEG_0003"])
        self.assertEqual(json.loads((saida / "relatorio.json").read_text(encoding="utf-8"))[0]["faixa"], "mediana")
        r = json.loads((saida / "relatorio.json").read_text(encoding="utf-8"))[0]
        self.assertTrue(any("O reconhecedor ouviu outra coisa" in a for a in r["avisos"]))

    def test_frase_curta_nao_e_reprovada_pelo_reconhecedor(self):
        # Nenhuma das três tomadas foi entendida. Em frase curta a nota não reprova: uma delas entra.
        codigo, saida, _ = self.rodar("--ate", 2.5, "--tomadas", 1, notas=[0.] * 12)
        self.assertEqual(codigo, 0)
        r = json.loads((saida / "relatorio.json").read_text(encoding="utf-8"))[0]
        self.assertTrue(r["audio"])
        self.assertEqual(r["palavras"], 0.)
        # Três tomadas na primeira leva e mais uma em cada configuração seguinte.
        self.assertEqual(len(self.chamadas), 5)

    def test_frase_curta_ganha_tres_tomadas_e_fica_a_mais_clara(self):
        # "Tudo bem?" tem duas palavras: três tomadas, mesmo pedindo uma, e fica a de melhor nota.
        codigo, saida, _ = self.rodar("--ate", 2.5, "--tomadas", 1, notas=[.5, 0., 1.])
        self.assertEqual(codigo, 0)
        r = json.loads((saida / "relatorio.json").read_text(encoding="utf-8"))[0]
        self.assertEqual((r["tomada"], r["palavras"]), ("SEG_0001_t3", 1.))
        self.assertEqual(len(self.chamadas), 3)

    def test_diagnostico_so_diz_nao_coube_quando_nao_cabia(self):
        import dub
        # O caso do relatório da rodada 28: tomada de 1,71 s numa janela de 2,08 s, entendida em 80%.
        self.assertIn("preterida", dub.diagnostico([(.8, 1.71), (.4, 1.5)], 4, 2.08, 1.15))
        self.assertNotIn("não coube", dub.diagnostico([(.8, 1.71)], 4, 2.08, 1.15))
        self.assertIn("não coube", dub.diagnostico([(1., 2.94)], 4, 2.08, 1.15))
        self.assertIn("pronúncia", dub.diagnostico([(.4, 1.5)], 4, 2.08, 1.15))

    def test_na_fala_curta_a_tomada_entendida_ganha_da_que_cabe_mas_saiu_errada(self):
        # Duas tomadas curtas que o reconhecedor ouviu como outra coisa e uma longa, entendida.
        duracoes = iter([800, 1700, 800])
        codigo, saida, _ = self.rodar("--ate", 2.5, "--tomadas", 1, "--sem-replanejar", notas=[0., 1., 0.],
                                      tomada=lambda t: som(next(duracoes, 800)))
        self.assertEqual(codigo, 0)
        r = json.loads((saida / "relatorio.json").read_text(encoding="utf-8"))[0]
        self.assertEqual((r["tomada"], r["palavras"]), ("SEG_0001_t2", 1.))
        self.assertTrue(any(aviso.startswith("Não coube") for aviso in r["avisos"]))
        self.assertNotIn("conflito", r)

    def test_tomada_ouvida_inteira_ganha_da_apenas_aceitavel(self):
        codigo, saida, _ = self.rodar("--de", 5, notas=[.67, 1.])
        r = json.loads((saida / "relatorio.json").read_text(encoding="utf-8"))[0]
        self.assertEqual(r["tomada"], "SEG_0003_t2")

    def test_com_as_vozes_do_dub_a_fala_original_nao_guia_a_pronuncia(self):
        # O exemplo que o modelo imita é a voz em português, nunca a fala estrangeira.
        codigo, saida, _ = self.rodar("--tomadas", 2, "--vozes-do-dub")
        self.assertEqual(codigo, 0)
        self.assertFalse(any(c["estilo"] for c in self.chamadas))
        resumo = json.loads((saida / "resumo.json").read_text(encoding="utf-8"))
        self.assertEqual(resumo["entonacao_guiada"], 0)

    def test_com_a_voz_clonada_a_tomada_que_segue_o_ator_tem_a_vez(self):
        # As duas tomadas cabem e dizem o texto. Fica a primeira, guiada pela fala original.
        codigo, saida, _ = self.rodar("--tomadas", 2, "--de", 5, notas=[1., 1.], intensas=True)
        self.assertEqual(codigo, 0)
        self.assertEqual([c["estilo"] for c in self.chamadas], [True, True])
        r = json.loads((saida / "relatorio.json").read_text(encoding="utf-8"))
        self.assertTrue(all(x["entonacao_guiada"] and x["faixa"] == "aprovada" for x in r))
        # E a voz do Dub não entra de reserva: trocaria de voz no meio da cena.
        self.assertFalse(any("audio_reserva" in l for l in json.loads((saida / "roteiro.json").read_text(encoding="utf-8"))))

    def test_expressao_mede_a_fala_contra_o_normal_do_personagem(self):
        partes, falas = [], []
        for n, nivel in enumerate([.1, .1, .1, .1, .5, .02]):
            partes += [silencio(200), som(1000, 200, nivel)]
            falas.append(dict(segment_id=f"S{n}", character_id="C1", start=n * 1.2 + .2, end=n * 1.2 + 1.2))
        e = completo.expressoes(falas, np.concatenate(partes))
        self.assertGreater(e["S4"], e["S0"] + .2)
        self.assertLess(e["S5"], e["S0"] - .1)
        self.assertTrue(all(.3 <= v <= 1 for v in e.values()))

    def test_por_padrao_o_tom_da_voz_segue_o_da_fala_original(self):
        # Original a 140 Hz na segunda fala; a tomada sai a 180 Hz. O ajuste aproxima, até 1,7 semitom.
        codigo, saida, _ = self.rodar("--tomadas", 1, tomada=lambda t: som(800, 180))
        r = json.loads((saida / "relatorio.json").read_text(encoding="utf-8"))
        self.assertTrue(all(l["semitons"] == "auto" for l in json.loads((saida / "roteiro.json").read_text(encoding="utf-8"))))
        ze = next(x for x in r if x["personagem"] == "Seu_Z")
        self.assertTrue(ze["timbre"]["aplicado"])
        self.assertLess(ze["timbre"]["semitons"], -1)
        codigo, saida2, _ = self.rodar("--tomadas", 1, "--sem-timbre", tomada=lambda t: som(800, 180), saida="sem")
        self.assertNotIn("timbre", json.loads((saida2 / "relatorio.json").read_text(encoding="utf-8"))[0])

    def test_vozes_proprias_substituem_as_do_dub(self):
        motor.salvar(self.raiz / "minha.wav", som(3000, 200))
        (self.raiz / "vozes.json").write_text(json.dumps({"Lucia": "minha.wav", "Seu_Z": "minha.wav"}), encoding="utf-8")
        codigo, saida, _ = self.rodar("--tomadas", 1, "--vozes", self.raiz / "vozes.json")
        self.assertEqual(codigo, 0)
        self.assertEqual({c["ref"] for c in self.chamadas}, {"minha.wav"})

    def test_vozes_do_dub_continuam_disponiveis(self):
        codigo, _, _ = self.rodar("--tomadas", 1, "--vozes-do-dub")
        self.assertEqual(codigo, 0)
        self.assertEqual({c["ref"] for c in self.chamadas}, {"Lucia.wav", "Seu_Z.wav"})

    def test_biblioteca_separa_a_voz_normal_da_intensa_e_ignora_fala_suja(self):
        # Quatro falas normais, duas bem mais altas, uma sobreposta e uma de outro personagem.
        partes, falas, t = [], [], 0.
        for n, (nivel, extra) in enumerate([(.1, {}), (.1, {}), (.4, {}), (.1, {}), (.4, {}), (.1, {}),
                                            (.9, dict(overlapped=True)), (.1, dict(character_id="C2"))]):
            partes += [silencio(300), som(1500, 200, nivel)]
            falas.append(dict(dict(segment_id=f"S{n}", character_id="C1", start=t + .3, end=t + 1.8,
                                   speaker_status="confirmed", kind="speech"), **extra))
            t += 1.8
        original = np.concatenate(partes)
        mapa, avisos, recusadas = completo.referencias_originais(
            falas, {"C1": "Lucia", "C2": "Ze"}, original, self.raiz / "vozes", {"Ze": "vozes/Ze.wav"})
        self.assertEqual(recusadas, set())
        self.assertEqual(set(mapa["Lucia"]), {"natural", "tenso", "urgente"})
        self.assertEqual(mapa["Lucia"]["tenso"], mapa["Lucia"]["urgente"])
        # A intensa tem só as duas falas altas (3 s mais as pausas); a sobreposta ficou de fora.
        self.assertLess(len(motor.ler(self.raiz / "vozes" / "Lucia.intensa.wav")), 3.6 * motor.SR)
        self.assertGreater(len(motor.ler(self.raiz / "vozes" / "Lucia.natural.wav")), 6 * motor.SR)
        self.assertEqual(mapa["Ze"], {"natural": "vozes/Ze.natural.wav"})
        self.assertEqual(avisos, [])

    def test_fala_com_a_voz_de_outra_pessoa_fica_fora_da_biblioteca(self):
        # Seis falas do personagem; duas delas (S2 e S5) têm, na verdade, outra voz.
        partes, falas = [], []
        for n in range(8):
            outra = n in (2, 5)
            partes += [silencio(300), som(1500, 300 if outra or n >= 6 else 200)]
            falas.append(dict(segment_id=f"S{n}", character_id="C2" if n >= 6 else "C1",
                              start=n * 1.8 + .3, end=n * 1.8 + 1.8, speaker_status="confirmed", kind="speech"))
        original = np.concatenate(partes)

        def identidade(x):  # o vetor aponta para um lado ou outro conforme o tom do trecho
            agudo = np.argmax(np.abs(np.fft.rfft(x[:4800]))) * motor.SR / 4800 > 250
            return np.array([.2, .98]) if agudo else np.array([.98, .2])

        mapa, _, recusadas = completo.referencias_originais(
            falas, {"C1": "Lucia", "C2": "Ze"}, original, self.raiz / "vozes", {}, identidade)
        self.assertEqual(recusadas, {"S2", "S5"})
        # A referência da Lucia tem só as quatro falas dela: 6 s, mais as pausas.
        self.assertLess(len(motor.ler(self.raiz / "vozes" / "Lucia.natural.wav")), 7 * motor.SR)

    def test_fala_reprovada_nao_guia_a_interpretacao(self):
        linhas = [dict(segment_id="A", character_id="X", start=0., end=2.),
                  dict(segment_id="B", character_id="X", start=2., end=4., guia_de_voz=False),
                  dict(segment_id="C", character_id="X", start=4., end=6.)]
        original = np.concatenate([som(2000, 200), som(2000, 300), som(2000, 200)])
        self.assertIsNone(dub.guia_de_entonacao(original, linhas, 1))
        # A fala C usa a A como vizinha e pula a B.
        self.assertEqual(len(dub.guia_de_entonacao(original, linhas, 2)), 4 * motor.SR)

    def test_fala_que_nao_cabe_tenta_o_texto_encurtado(self):
        # "Você está bem, senhorita?" sai com 2,4 s e não cabe em 1,3 s. "Tá bem?" sai com 0,9 s e cabe.
        _, _, falas, _ = completo.ler_projeto(self.projeto)
        falas[0]["target_text"] = "Você está bem, senhorita?"
        self.gravar("segments.json", falas)
        codigo, saida, _ = self.rodar("--ate", 2.5, "--tomadas", 1,
                                      tomada=lambda t: som(900 if t == "Tá bem?" else 2400))
        self.assertEqual(codigo, 0)
        r = json.loads((saida / "relatorio.json").read_text(encoding="utf-8"))[0]
        self.assertEqual((r["texto"], r["texto_original"]), ("Tá bem?", "Você está bem, senhorita?"))
        self.assertIn("Tá bem?", (saida / "dublado.pt-BR.srt").read_text(encoding="utf-8"))
        rodada = (saida / "relatorio.md").read_text(encoding="utf-8")
        self.assertIn("| Você está bem, senhorita? | Tá bem? |", rodada)
        resumo = json.loads((saida / "resumo.json").read_text(encoding="utf-8"))
        self.assertEqual((resumo["encurtadas"], resumo["nao_couberam"]), (["SEG_0001"], []))

    def test_fala_que_nao_cabe_de_jeito_nenhum_entra_e_avisa_o_conflito(self):
        # 3 s para 1,3 s de janela, e a fala seguinte começa 2 s depois do início desta:
        # nem a 1,25× ela termina antes da seguinte.
        codigo, saida, _ = self.rodar("--sem-replanejar", "--tomadas", 1, "--ate", 4.5, tomada=lambda t: som(3000))
        self.assertEqual(codigo, 0)
        r = json.loads((saida / "relatorio.json").read_text(encoding="utf-8"))
        self.assertTrue(all(x["audio"] for x in r))
        self.assertTrue(r[0]["conflito"])
        self.assertTrue(any("Conflito" in a for a in r[0]["avisos"]))
        # A fala inteira está na prévia: há voz depois do fim da janela dela (2,3 s).
        previa = motor.ler(saida / "previa.wav")
        self.assertGreater(motor.rms(previa[round(2.4 * motor.SR):round(2.9 * motor.SR)]), .01)
        resumo = json.loads((saida / "resumo.json").read_text(encoding="utf-8"))
        self.assertEqual((resumo["pendentes"], resumo["conflitos"]), ([], ["SEG_0001"]))
        self.assertIn("Conflito", (saida / "relatorio.md").read_text(encoding="utf-8"))

    def test_ultimo_recurso_nao_passa_de_1_15(self):
        # 2,3 s: só a 1,21× terminaria antes da fala seguinte. O teto é 1,15×: fica o aviso de conflito.
        codigo, saida, _ = self.rodar("--sem-replanejar", "--tomadas", 1, "--ate", 4.5, tomada=lambda t: som(2300))
        r = json.loads((saida / "relatorio.json").read_text(encoding="utf-8"))[0]
        self.assertLessEqual(r["taxa"], 1.15)
        self.assertTrue(any(a.startswith("Não coube") for a in r["avisos"]))

    def test_pausa_interna_encolhe_antes_de_acelerar_mais(self):
        # Duas palavras com 0,7 s de silêncio no meio: sem a pausa, a fala cabe antes da seguinte.
        fala = np.concatenate([som(800), silencio(700), som(800)])
        codigo, saida, _ = self.rodar("--sem-replanejar", "--tomadas", 1, "--ate", 4.5, tomada=lambda t: fala)
        r = json.loads((saida / "relatorio.json").read_text(encoding="utf-8"))[0]
        self.assertNotIn("conflito", r)
        self.assertLessEqual(r["taxa"], 1.15)
        previa = motor.ler(saida / "previa.wav")
        self.assertLess(motor.rms(previa[round(2.95 * motor.SR):round(3.0 * motor.SR)]), .001)

    def test_pausa_esgotada_preserva_limite_personalizado(self):
        _, saida, _ = self.rodar("--sem-replanejar", "--tomadas", 1, "--ate", 4.5,
                                 "--aceleracao-necessaria", 1.09, tomada=lambda t: som(2300))
        r = json.loads((saida / "relatorio.json").read_text(encoding="utf-8"))[0]
        self.assertTrue(r["ultimo_recurso"])
        self.assertLessEqual(r["taxa"], 1.09)

    def test_ultimo_recurso_respeita_teto_mesmo_com_risco_de_conflito(self):
        _, saida, _ = self.rodar("--sem-replanejar", "--tomadas", 1, "--ate", 4.5, tomada=lambda t: som(2300))
        r = json.loads((saida / "relatorio.json").read_text(encoding="utf-8"))[0]
        self.assertLessEqual(r["taxa"], 1.15)
        self.assertTrue(r["passa_da_janela_s"] > 0)
        self.assertTrue(r["ultimo_recurso"])
        self.assertFalse(any("para não entrar" in a for a in r["avisos"]))

    def test_voz_de_outro_personagem_troca_a_fala_de_dono(self):
        # A terceira fala está com a Lucia (210 Hz), mas a voz dela no original é a do Zé (140 Hz).
        _, _, falas, _ = completo.ler_projeto(self.projeto)
        falas += [dict(falas[1], segment_id="SEG_0004", start=6.6, end=7.6, audio_hash=""),
                  dict(falas[0], segment_id="SEG_0005", start=0., end=.9, audio_hash="")]
        falas[2]["speaker_status"] = "uncertain"
        self.gravar("segments.json", falas)
        guia = np.concatenate([som(900), silencio(100), som(1000), silencio(1000), som(1000, 140),
                               silencio(1200), som(1000, 140), silencio(400), som(1000, 140), silencio(400)])
        motor.salvar(self.projeto / "voz.wav", guia)
        codigo, saida, tela = self.rodar("--tomadas", 1, "--de", 5, "--ate", 6.5)
        self.assertIn("Personagem corrigido pela voz: SEG_0003 era de Lucia.", tela)
        r = json.loads((saida / "relatorio.json").read_text(encoding="utf-8"))[0]
        self.assertEqual(r["personagem"], "Seu_Z")
        self.assertIn("| SEG_0003 | Lucia | Seu_Z |", (saida / "relatorio.md").read_text(encoding="utf-8"))

    def cena_de_tres(self, perdas, grande):
        """Modelo pequeno que não muda nada e confere pelas `perdas`; modelo maior com as respostas de `grande`."""
        class Pequeno:
            perguntas = segundos = 0

            def adaptar(self, cena, k, recusada=None):
                return None, None, []

            def fidelidade(self, ingles, texto):
                return perdas.get(texto, [])

        class Maior:
            pedidos = []

            def adaptar(self, cena, k, recusada=None):
                Maior.pedidos.append((cena[k]["source_text"], recusada))
                return next(grande[cena[k]["source_text"]]), None, []
        _, _, falas, nomes = completo.ler_projeto(self.projeto)
        for f, ingles in zip(falas, ("one here", "two right here", "three of them here")):
            f["source_text"] = ingles
        return falas, nomes, Pequeno(), Maior

    def test_modelo_maior_so_refaz_a_fala_que_perdeu_sentido(self):
        falas, nomes, pequeno, Maior = self.cena_de_tres(
            {"Tudo certo.": ["two"]}, {"two right here": iter(["Dois, bem aqui."])})
        mudancas, _, refeitas = completo.revisar_traducao(falas, nomes, {}, {}, pequeno, maior=Maior(), regras=False)
        self.assertEqual(refeitas, ["SEG_0002"])
        self.assertEqual(mudancas, {"SEG_0002": ("Tudo certo.", "Dois, bem aqui.")})
        self.assertEqual((falas[1]["perdas_de_sentido"], falas[1]["modelo_do_texto"]), ([], "maior"))
        self.assertEqual(falas[0]["perdas_de_sentido"], [])

    def test_proposta_do_maior_que_perde_mais_volta_com_o_motivo(self):
        falas, nomes, pequeno, Maior = self.cena_de_tres(
            {"Tudo certo.": ["two"], "Certo.": ["two", "here"]},
            {"two right here": iter(["Certo.", "Dois, bem aqui."])})
        mudancas, recusas, _ = completo.revisar_traducao(falas, nomes, {}, {}, pequeno, maior=Maior(), regras=False)
        self.assertEqual(Maior.pedidos, [("two right here", None), ("two right here", "«Certo.»: perdeu two, here")])
        self.assertEqual(falas[1]["target_text"], "Dois, bem aqui.")
        self.assertIn("normal: «Certo.» (perdeu: two, here)", recusas["SEG_0002"])

    def test_versao_curta_que_perde_sentido_nao_vira_alternativa(self):
        class Modelo:
            def adaptar(self, cena, k, recusada=None):
                return (None, "Vamos.", []) if k == 2 else (None, None, [])

            def fidelidade(self, ingles, texto):
                return ["daqui"] if texto == "Vamos." else []
        _, _, falas, nomes = completo.ler_projeto(self.projeto)
        for f in falas:
            f["source_text"] = "three words here"
        _, recusas, _ = completo.revisar_traducao(falas, nomes, {}, {}, Modelo(), regras=False)
        self.assertEqual(falas[2]["alternativas"], [])
        self.assertEqual(recusas["SEG_0003"], ["curta: «Vamos.» (perdeu: daqui)"])

    def test_traducao_revisada_entra_no_roteiro_com_a_alternativa_curta(self):
        class Falso:
            def adaptar(self, cena, k):
                if cena[k]["source_text"] == "três":
                    return "Então vamos sair daqui.", "Vamos sair.", ["normal: «x» (motivo)"]
                return None, None, []
        _, _, falas, nomes = completo.ler_projeto(self.projeto)
        for f, ingles in zip(falas, ("um", "dois", "três")):
            f["source_text"] = ingles
        mudancas, recusas, _ = completo.revisar_traducao(falas, nomes, {}, {}, Falso(), de=5)
        self.assertEqual(mudancas, {"SEG_0003": ("Então vamos embora daqui agora.", "Então vamos sair daqui.")})
        self.assertEqual(list(recusas), ["SEG_0003"])
        linha = completo.montar_roteiro(self.projeto, falas, nomes, de=5)[0]
        self.assertEqual((linha["target_text"], linha["alternativas"], linha["texto_do_dub"]),
                         ("Então vamos sair daqui.", ["Vamos sair."], "Então vamos embora daqui agora."))

    def test_alternativa_curta_do_roteiro_e_tentada_antes_das_regras(self):
        _, _, falas, _ = completo.ler_projeto(self.projeto)
        linhas = [dict(segment_id="A", character_id="LIA", start=1.0, end=2.0, target_text="Você está muito bem hoje.",
                       estilo="natural", alternativas=["Tá ótima hoje."])]
        roteiro = self.raiz / "r" / "roteiro.json"
        roteiro.parent.mkdir()
        roteiro.write_text(json.dumps(linhas), encoding="utf-8")
        (self.projeto / "audio_cache" / "ref.wav").write_bytes((self.projeto / "audio_cache" / "h2.wav").read_bytes())
        (self.raiz / "r" / "vozes.json").write_text(json.dumps({"LIA": "../projeto/audio_cache/ref.wav"}))
        codigo, saida, _ = self.rodar("--tomadas", 1, "--roteiro", roteiro,
                                      tomada=lambda t: som(900 if t == "Tá ótima hoje." else 2500))
        r = json.loads((saida / "relatorio.json").read_text(encoding="utf-8"))[0]
        self.assertEqual((r["texto"], r["tomada"]), ("Tá ótima hoje.", "A_a1_t1"))
        self.assertEqual([c["texto"] for c in self.chamadas], ["Você está muito bem hoje.", "Tá ótima hoje."])

    def test_frase_partida_vira_uma_fala_so_com_a_janela_somada(self):
        linhas = [dict(segment_id="A", character_id="J", start=1., end=1.8, source_text="Well, you're pretty...",
                       target_text="Ah, é? Você é bem...", alternativas=["É? Você é bem..."]),
                  dict(segment_id="B", character_id="J", start=1.9, end=3., source_text="mean! And also crazy.",
                       target_text="Maldosa! E também louca.", alternativas=["Maldosa! E louca.", "Grossa e maluca!"]),
                  dict(segment_id="C", character_id="L", start=3.1, end=4., source_text="Don't call me crazy.",
                       target_text="Não me chama de louca.")]
        self.assertEqual(completo.juntar_frases(linhas), 1)
        self.assertEqual([l["segment_id"] for l in linhas], ["A", "C"])
        a = linhas[0]
        self.assertEqual((a["start"], a["end"], a["segmentos_origem"]), (1., 3., ["A", "B"]))
        self.assertEqual(a["target_text"], "Ah, é? Você é bem... maldosa! E também louca.")
        self.assertEqual(a["alternativas"], ["É? Você é bem... maldosa! E louca.", "É? Você é bem... grossa e maluca!"])

    def test_frase_inteira_de_outro_personagem_ou_sobreposta_nao_junta(self):
        base = [dict(segment_id="A", character_id="J", start=1., end=1.8, source_text="Well, you're pretty...", target_text="Você é..."),
                dict(segment_id="B", character_id="J", start=1.9, end=3., source_text="mean!", target_text="má!")]
        for mudanca in (dict(character_id="L"), dict(overlapped=True), dict(source_text="Mean!")):
            linhas = [dict(base[0]), dict(base[1], **mudanca)]
            self.assertEqual(completo.juntar_frases(linhas), 0)

    def test_tomada_boa_de_uma_rodada_anterior_dispensa_gerar_de_novo(self):
        # Primeira rodada: fica a t1 (aprovada). Segunda: o sintetizador só dá tomadas ruins, e a guardada continua valendo.
        self.rodar("--de", 5, "--tomadas", 1, notas=[1.])
        self.chamadas.clear()
        codigo, saida, _ = self.rodar("--de", 5, "--tomadas", 1, "--sem-encurtar", notas=[1.] + [.2] * 20, saida="segunda")
        r = json.loads((saida / "relatorio.json").read_text(encoding="utf-8"))[0]
        self.assertTrue(r["tomada_de_rodada_anterior"])
        self.assertEqual((r["tomada"], r["faixa"]), ("SEG_0003_anterior", "aprovada"))
        self.assertEqual(self.chamadas, [])
        self.assertIn("Tomadas aproveitadas de uma rodada anterior", (saida / "relatorio.md").read_text(encoding="utf-8"))

    def test_tomada_anterior_que_deixou_de_passar_concorre_com_as_novas(self):
        self.rodar("--de", 5, "--tomadas", 1, notas=[.95])
        # Medida de novo, a guardada cai para 0,6 (o reconhecedor varia). A nova, com 1,0, ganha.
        codigo, saida, _ = self.rodar("--de", 5, "--tomadas", 1, notas=[.6, 1.], saida="segunda",
                                      tomada=lambda t: som(1100))
        r = json.loads((saida / "relatorio.json").read_text(encoding="utf-8"))[0]
        self.assertEqual(r["tomada"], "SEG_0003_t1")
        self.assertNotIn("tomada_de_rodada_anterior", r)

    def test_replanejar_usa_o_silencio_depois_e_antes_e_nao_passa_dos_limites(self):
        linhas = [dict(segment_id="A", start=1., end=2., inicio_do_ator=1., fim_do_ator=2.),
                  dict(segment_id="B", start=3., end=4., inicio_do_ator=3., fim_do_ator=4.),
                  dict(segment_id="C", start=4.6, end=5.6, inicio_do_ator=4.6, fim_do_ator=5.6)]
        # B precisa de 1,7 s: tem 1 s de janela, 0,6 s de silêncio depois e 1 s antes.
        mudou = completo.replanejar(linhas, {"A": 1., "B": 1.7, "C": 1.})
        b = linhas[1]
        self.assertAlmostEqual(b["end"], 4.5)                    # no máximo 0,5 s depois do ator
        self.assertAlmostEqual(b["start"], 2.8)                  # e os 0,2 s que faltam, antes
        self.assertEqual((b["guia_inicio"], b["guia_fim"]), (3., 4.))
        self.assertEqual(mudou["B"]["falta"], 0)
        self.assertEqual(linhas[2]["start"], 4.6)                # ninguém foi empurrado
        # Nenhuma janela começa antes de a anterior terminar, mesmo quando a fala começa mais cedo.
        linhas = [dict(segment_id="A", start=1., end=2., inicio_do_ator=1., fim_do_ator=2.),
                  dict(segment_id="B", start=2.25, end=3., inicio_do_ator=2.25, fim_do_ator=3.),
                  dict(segment_id="C", start=3.02, end=4., inicio_do_ator=3.02, fim_do_ator=4.)]
        completo.replanejar(linhas, {"A": .8, "B": .95, "C": 1.})
        self.assertLess(linhas[1]["start"], 2.25)
        self.assertTrue(all(a["end"] <= b["start"] for a, b in zip(linhas, linhas[1:])))

    def test_replanejar_empurra_a_seguinte_so_se_ela_tem_sobra_e_nao_acumula(self):
        def cena():
            return [dict(segment_id=i, start=t, end=t + 1, inicio_do_ator=t, fim_do_ator=t + 1.)
                    for i, t in (("A", 1.), ("B", 2.05), ("C", 3.1), ("D", 4.15))]
        # A precisa de 1,3 s e está colada em B, que só precisa de 0,7 s. Primeiro A começa
        # 0,2 s antes; o 0,1 s que falta vem de B, que começa esse tanto depois.
        linhas = cena()
        mudou = completo.replanejar(linhas, {"A": 1.3, "B": .7, "C": 1., "D": 1.})
        self.assertEqual((mudou["A"]["antes"], mudou["A"]["empurra"]), (.2, .1))
        self.assertAlmostEqual(linhas[0]["start"], .8)
        self.assertAlmostEqual(linhas[1]["start"], 2.15)
        self.assertAlmostEqual(linhas[1]["end"], 3.05)            # B termina onde já terminaria
        self.assertEqual((linhas[2]["start"], linhas[3]["start"]), (3.1, 4.15))   # o atraso morre em B
        # Se B também não tem sobra, ninguém é empurrado e a falta fica registrada.
        linhas = cena()
        mudou = completo.replanejar(linhas, {"A": 1.3, "B": 1., "C": 1., "D": 1.})
        self.assertEqual(linhas[1]["start"], 2.05)
        self.assertAlmostEqual(mudou["A"]["falta"], .1)

    def test_segunda_passada_resolve_a_fala_que_nao_coube(self):
        # 1,6 s para 1,3 s de janela: não cabe em 1,08×. Há 1 s de silêncio depois da primeira fala
        # e a segunda passada dá a ela o tempo medido.
        codigo, saida, tela = self.rodar("--tomadas", 1, "--ate", 2.5, tomada=lambda t: som(1600))
        self.assertIn("segunda passada", tela)
        r = json.loads((saida / "relatorio.json").read_text(encoding="utf-8"))[0]
        self.assertNotIn("passa_da_janela_s", r)
        self.assertLessEqual(r["taxa"], motor.LIMITE + .001)
        resumo = json.loads((saida / "resumo.json").read_text(encoding="utf-8"))
        self.assertEqual((resumo["conflitos_de_voz"], resumo["atraso_acumulado_ms"]), ({}, 0))
        self.assertIn("SEG_0001", resumo["janelas_refeitas"])
        self.assertTrue((self.raiz / "saida.passada1" / "relatorio.json").is_file())

    def test_estilo_da_fala_separa_o_grito_agudo_da_raiva_firme(self):
        self.assertEqual(completo.estilo_da_fala(.9, 4.5), "urgente")
        self.assertEqual(completo.estilo_da_fala(.9, 1.), "tenso")
        self.assertEqual(completo.estilo_da_fala(.9, None), "tenso")
        self.assertEqual(completo.estilo_da_fala(.55, 4.5), "natural")
        self.assertEqual(completo.estilo_da_fala(.35, 0.), "contido")

    def test_comparacao_poe_o_texto_da_referencia_ao_lado_do_da_rodada(self):
        relatorio = [dict(id="A", inicio=64., texto="Tá tudo bem?", audio=True),
                     dict(id="B", inicio=66., texto="Sai daqui?", audio=True),
                     dict(id="C", inicio=120., texto="Depois.", audio=True)]
        palavras = [(.2, .5, "Tá"), (.5, .8, "tudo"), (.8, 1.1, "bem?"), (2.2, 2.6, "Bora"), (2.6, 3., "sair?"), (40., 41., "Outra")]
        linhas = completo.comparar_com_referencia(palavras, relatorio, deslocamento=63.9, duracao=34.)
        self.assertEqual([(l["id"], l["referencia"], l["semelhanca"]) for l in linhas],
                         [("A", "Tá tudo bem?", 1.), ("B", "Bora sair?", 0.)])

    def test_referencia_reprovada_na_prova_e_trocada_pela_melhor_do_personagem(self):
        mapa = {"Jason": {"natural": "vozes/J.natural.wav", "tenso": "vozes/J.intensa.wav", "urgente": "vozes/J.urgente.wav"},
                "Lucia": {"natural": "vozes/L.natural.wav"}, "Guarda": "vozes/reserva.wav",
                "Rui": {"natural": "vozes/R.natural.wav", "tenso": "vozes/R.intensa.wav"}}
        notas = {"vozes/J.natural.wav": .2, "vozes/J.intensa.wav": .3, "vozes/J.urgente.wav": .9,
                 "vozes/L.natural.wav": .4, "vozes/R.natural.wav": .3, "vozes/R.intensa.wav": .5}
        provas, trocas = completo.provar_referencias(mapa, notas.get)
        self.assertEqual(set(mapa["Jason"].values()), {"vozes/J.urgente.wav"})
        self.assertEqual([t[:2] for t in trocas], [("Jason", "natural"), ("Jason", "tenso")])
        # Sem nenhuma aprovada, nada muda: trocar uma ruim por outra ruim não ajuda.
        self.assertEqual(mapa["Rui"], {"natural": "vozes/R.natural.wav", "tenso": "vozes/R.intensa.wav"})
        self.assertEqual(mapa["Lucia"], {"natural": "vozes/L.natural.wav"})

    def test_comparacao_com_a_rodada_anterior(self):
        antes = [dict(id="A", inicio=1., texto="Sai daqui?", palavras=1., taxa=1.), dict(id="Z", inicio=9., texto="x")]
        agora = [dict(id="A", inicio=1., texto="Bora daqui?", palavras=.5, taxa=1.1), dict(id="B", inicio=2., texto="novo")]
        linhas = completo.comparar_com_anterior(agora, antes)
        self.assertEqual([(l["id"], l["texto_antes"], l["texto"], l["palavras_antes"], l["palavras"]) for l in linhas],
                         [("A", "Sai daqui?", "Bora daqui?", 1., .5)])

    def test_quem_reage_e_de_quem_se_falou(self):
        def cena():
            return [dict(segment_id="A", character_id="P", start=0., end=1.5, source_text="Really? We gotta run these plates."),
                    dict(segment_id="B", character_id="L", start=1.6, end=4., source_text="Yeah, he wanted to drive, but he drives badly."),
                    dict(segment_id="C", character_id="P", start=4., end=4.6, source_text="What?", speaker_status="uncertain"),
                    dict(segment_id="D", character_id="J", start=9., end=10., source_text="Okay.")]
        generos = {"P": "male", "J": "male", "L": "female"}
        falas = cena()
        self.assertEqual(completo.reacao_do_citado(falas, {"P": "Policial"}, generos), {"C": "Policial"})
        self.assertEqual(falas[2]["character_id"], "J")
        # Dois homens possíveis além de quem ouvia: não decide.
        falas = cena() + [dict(segment_id="E", character_id="X", start=11., end=12., source_text="Hi.")]
        self.assertEqual(completo.reacao_do_citado(falas, {}, dict(generos, X="male")), {})
        # Fala longa não é reação; e sem "he" não há citado.
        falas = cena(); falas[2]["source_text"] = "What did you just say?"
        self.assertEqual(completo.reacao_do_citado(falas, {}, generos), {})
        falas = cena(); falas[1]["source_text"] = "Yeah, it is a new car."
        self.assertEqual(completo.reacao_do_citado(falas, {}, generos), {})

    def test_quem_repete_a_ordem_e_quem_a_deu(self):
        falas = [dict(segment_id="A", character_id="L", start=1., end=1.4, source_text="That's enough."),
                 dict(segment_id="B", character_id="J", start=1.5, end=3., source_text="Oh, yeah? Well, you're pretty mean."),
                 dict(segment_id="C", character_id="P", start=3.2, end=4.5, source_text="I said that's enough.")]
        self.assertEqual(completo.eco_de_ordem(falas, {"L": "Lucia", "P": "Policial"}), {"A": "Lucia"})
        self.assertEqual((falas[0]["character_id"], falas[0]["personagem_anterior"]), ("P", "Lucia"))

    def test_eco_nao_mexe_em_fala_longa_e_confirmada_nem_em_frase_diferente(self):
        base = [dict(segment_id="A", character_id="L", start=1., end=2.5, source_text="That's enough."),
                dict(segment_id="C", character_id="P", start=3.2, end=4.5, source_text="I said that's enough.")]
        self.assertEqual(completo.eco_de_ordem([dict(f) for f in base], {}), {})
        outra = [dict(base[0], end=1.4, source_text="Stop it."), dict(base[1])]
        self.assertEqual(completo.eco_de_ordem(outra, {}), {})
        mesma_pessoa = [dict(base[0], end=1.4, character_id="P"), dict(base[1])]
        self.assertEqual(completo.eco_de_ordem(mesma_pessoa, {}), {})

    def test_a_voz_recebe_estou_e_a_legenda_fica_com_to(self):
        _, _, falas, _ = completo.ler_projeto(self.projeto)
        falas[2]["target_text"] = "Eu tô indo embora agora."
        self.gravar("segments.json", falas)
        codigo, saida, _ = self.rodar("--de", 5, "--tomadas", 1)
        self.assertEqual(self.chamadas[0]["texto"], "Eu estou indo embora agora.")
        self.assertIn("Eu tô indo embora agora.", (saida / "dublado.pt-BR.srt").read_text(encoding="utf-8"))

    def test_com_descartar_a_fala_que_nao_cabe_fica_sem_dublagem(self):
        with self.assertRaises(ValueError):
            self.rodar("--tomadas", 1, "--ate", 2.5, "--descartar", tomada=lambda t: som(2400))

    def test_ultimo_recurso_acelera_ate_o_teto_e_avisa(self):
        # 1,85 s para 1,6 s de janela: 1,16×. Passa de 1,08× e cabe no teto de 1,2×.
        _, _, falas, _ = completo.ler_projeto(self.projeto)
        for f in falas:
            f["audio_hash"] = ""  # sem reserva
        self.gravar("segments.json", falas)
        (self.projeto / "audio_cache" / "ref.wav").write_bytes((self.projeto / "audio_cache" / "h2.wav").read_bytes())
        linhas = [dict(segment_id="A", character_id="LIA", start=1.0, end=2.6, target_text="Oi.", estilo="natural")]
        roteiro = self.raiz / "r" / "roteiro.json"
        roteiro.parent.mkdir()
        roteiro.write_text(json.dumps(linhas), encoding="utf-8")
        (self.raiz / "r" / "vozes.json").write_text(json.dumps({"LIA": "../projeto/audio_cache/ref.wav"}))
        codigo, saida, _ = self.rodar("--sem-replanejar", "--tomadas", 1, "--roteiro", roteiro, "--aceleracao-maxima", 1.2, tomada=lambda t: som(1850))
        self.assertEqual(codigo, 0)
        r = json.loads((saida / "relatorio.json").read_text(encoding="utf-8"))[0]
        self.assertGreater(r["taxa"], motor.LIMITE)
        self.assertLessEqual(r["taxa"], 1.2)
        self.assertTrue(any("Acelerada além" in a for a in r["avisos"]))
        resumo = json.loads((saida / "resumo.json").read_text(encoding="utf-8"))
        self.assertEqual(resumo["aceleradas_alem_de_1_08"], 1)

    def test_revisar_para_antes_da_voz(self):
        codigo, saida, tela = self.rodar("--revisar")
        self.assertEqual(codigo, 0)
        self.assertEqual(self.chamadas, [])
        self.assertTrue((saida / "roteiro.json").is_file() and (saida / "vozes.json").is_file())
        self.assertFalse((saida / "previa.wav").exists())
        self.assertIn("--roteiro", tela)

    def test_projeto_sem_voz_separada_e_recusado(self):
        self.gravar("project.json", dict(separated=False, voice_path="voz.wav", background_path="fundo.wav"))
        with self.assertRaisesRegex(ValueError, "voz separada"):
            self.rodar()

    def test_modelo_baixado_errado_e_recusado_e_o_certo_nao_e_baixado_de_novo(self):
        pasta = self.raiz / "modelo"
        certo = {nome: nome.encode() for nome in completo.MODELO}
        somas = {nome: hashlib.sha256(dados).hexdigest() for nome, dados in certo.items()}

        def obter(url, destino, conteudo=certo):
            Path(destino).write_bytes(conteudo[url.removeprefix(completo.ORIGEM)])
        with patch.dict(completo.MODELO, somas), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(len(completo.baixar_modelo(pasta, obter)), len(somas))
            self.assertEqual(completo.baixar_modelo(pasta, obter), [])
            # O site devolve um texto de erro no lugar do arquivo.
            (pasta / "tokenizer.json").write_bytes(b"limite de acesso")
            erro = dict(certo, **{"tokenizer.json": b"We had to rate limit your IP"})
            with self.assertRaisesRegex(ValueError, "diferente do esperado"):
                completo.baixar_modelo(pasta, lambda u, d: obter(u, d, erro))
            self.assertFalse((pasta / "tokenizer.json.baixando").exists())


class Entonacao(unittest.TestCase):
    def test_guia_de_entonacao_junta_falas_do_mesmo_personagem(self):
        original = np.concatenate([som(1000), silencio(500), som(1500, 300), silencio(500), som(800)])
        linhas = [dict(character_id="A", start=0, end=1.0), dict(character_id="B", start=1.5, end=3.0),
                  dict(character_id="A", start=3.5, end=4.3)]
        x = dub.guia_de_entonacao(original, linhas, 2, minimo=1.5)
        # 0,8 s da própria fala, por último, mais 1 s da outra fala de A. Nada de B.
        self.assertEqual(len(x), round(1.8 * motor.SR))
        np.testing.assert_array_equal(x[-round(.8 * motor.SR):], original[round(3.5 * motor.SR):round(4.3 * motor.SR)])
        # Sozinha e curta demais para o motor: sem guia.
        self.assertIsNone(dub.guia_de_entonacao(original, linhas[1:], 1, minimo=1.5))
        # Fala sobreposta não serve de guia.
        linhas[2]["overlapped"] = True
        self.assertIsNone(dub.guia_de_entonacao(original, linhas, 2))


if __name__ == "__main__":
    unittest.main()
