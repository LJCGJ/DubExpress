import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import wave

import numpy as np

import completo
import conferir
import conteudo
import mixagem
import motor


def segmento(i="A", inicio=0., fim=2., **extra):
    base = dict(segment_id=i, start=inicio, end=fim, kind="speech", source_text="Can you hear me?",
                target_text="Está me ouvindo?", character_id="C1", audio_hash="velho")
    return {**base, **extra}


class Conteudo(unittest.TestCase):
    def setUp(self):
        self.x = np.random.default_rng(18).normal(0, .04, motor.SR*6).astype("f")

    def decidir(self, *falas, **kwargs):
        return conteudo.analisar(falas, self.x, self.x*.1, **kwargs)

    def test_nao_interpreta_canto_efeitos_ou_idioma_inventado(self):
        for dados in [dict(kind="singing"), dict(kind="sfx"), dict(kind="growl"),
                      dict(source_text="[breathing]"), dict(source_text="♫ A voz ♫"),
                      dict(language="art"), dict(kind="fictional"), dict(fictional_language=True)]:
            with self.subTest(dados=dados):
                a, d = self.decidir(segmento(**dados))
                self.assertEqual(a, [])
                self.assertEqual(d["segmentos"][0]["acao"], "preservar")

    def test_idioma_incerto_real_e_ficticio_sao_diferentes(self):
        for dados in [dict(language="und"), dict(language="ta"), dict(language_probability=.23),
                      dict(kind="mixed")]:
            a, d = self.decidir(segmento(**dados))
            self.assertEqual(a, [])
            self.assertEqual(d["segmentos"][0]["acao"], "revisar")
        self.assertTrue(self.decidir(segmento(language="ta"), idioma="ta")[0])

    def test_agrupa_idioma_de_replicas_curtas_sem_usar_a_musica(self):
        chamadas = []
        def detectar(x):
            chamadas.append(len(x))
            return "ta", .88
        a, d = self.decidir(segmento(fim=.9), segmento("B", 1., 1.9),
                            segmento("C", 2., 4., kind="music"), detectar=detectar)
        self.assertEqual(chamadas, [round(1.8*motor.SR)])
        self.assertFalse(a)
        self.assertEqual(d["segmentos"][0]["medidas"]["idioma"], "ta")

    def test_analise_de_idioma_nao_transcreve_nem_forca_ingles(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        c = conferir.Conferente.__new__(conferir.Conferente)
        c.modelo = Mock()
        c.modelo.transcribe.return_value = (None, SimpleNamespace(language="ta", language_probability=.91))
        self.assertEqual(c.idioma(self.x), ("ta", .91))
        self.assertIsNone(c.modelo.transcribe.call_args.kwargs["language"])

    def test_nota_sustentada_e_transicao_com_dialogo(self):
        # Valores de intervalos observados no teste real, sem copiar a trilha.
        def dados(nota, fracao, variacao, passo, rel):
            return dict(nota_ms=nota, sustentacao=fracao, variacao=variacao,
                        passo=passo, voz_db=-27., fundo_relativo_db=rel)
        quadros = [dados(440,.28,6.4,.13,7), dados(300,.36,4.5,.13,8), dados(170,.12,7.3,.05,4),
                   dados(870,.81,1.6,.07,3), dados(840,.58,6,.12,5), dados(1130,.82,2.4,.08,6),
                   dados(990,.68,3.4,.1,7), dados(310,.52,2.7,.18,-1)]
        with patch("conteudo.medir", side_effect=quadros):
            falas = [segmento(str(k), k*3., (k+1)*3.) for k in range(len(quadros))]
            a, d = self.decidir(*falas)
        self.assertEqual([p["segment_id"] for p in a], ["7"])
        self.assertEqual(d["segmentos"][4]["acao"], "revisar")

    def test_recorte_manual_exige_origem_e_invalida_cache(self):
        f = segmento(kind="singing")
        r = dict(acao="dublar", origem=f["source_text"], inicio=.2, fim=1.3, fonte="Can you?", texto="Consegue?")
        a, d = self.decidir(f, regras={"A": r})
        self.assertEqual(a[0]["target_text"], "Consegue?")
        self.assertFalse(a[0]["audio_hash"])
        self.assertEqual(d["proteger"], [(0., .2), (1.3, 2.)])
        self.assertEqual(f["kind"], "singing")
        for ajuste in (dict(fim=3), dict(origem="Outra cena"), dict(acao="ignorar"), dict(texto="")):
            with self.assertRaises(ValueError):
                self.decidir(f, regras={"A": {**r, **ajuste}})

    def test_nao_deixa_meia_frase_nem_voz_sobre_o_canto(self):
        a, _ = self.decidir(segmento(source_text="I need to"), segmento("B", 2., 4., kind="mixed", source_text="go."))
        self.assertFalse(a)
        a, _ = self.decidir(segmento(), segmento("B", .2, .6, kind="singing"))
        self.assertFalse(a)

    def test_nao_junta_frases_atraves_de_um_trecho_protegido(self):
        linhas = [segmento(source_text="I need to"), segmento("B", 2.6, 3., source_text="go.")]
        self.assertEqual(completo.juntar_frases(linhas, [(2., 2.5)]), 0)
        linhas[0].update(inicio_do_ator=0, fim_do_ator=2., end=2.4)
        conteudo.delimitar(linhas, [(2., 2.5)])
        self.assertEqual(linhas[0]["end"], 2.)

    def test_nao_aprova_nasal_trocada_por_outra_palavra(self):
        self.assertLess(conferir.nota("Minhas duas mães.", "Minhas duas mais."), .75)
        self.assertEqual(conferir.nota("Minhas duas mães.", "Minhas duas maes."), 1.)

    def test_preserva_fricativa_final_fraca_sem_acrescentar_a_proxima_palavra(self):
        x = np.r_[np.full(12000,.2), np.full(2400,.006), np.zeros(2400), np.full(480,.003)]
        self.assertEqual(len(motor.recorte(x)), 14400)


class Mixagem(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.p = Path(tmp.name)
        self.origem = np.random.default_rng(3).integers(-2000,2000,(6*44100,2), dtype="<i2")
        for nome, x in (("source_44k", self.origem), ("fundo", self.origem*0), ("previa", self.origem*0+800)):
            with wave.open(str(self.p/(nome+".wav")), "wb") as w:
                w.setparams((2,2,44100,0,"NONE",""))
                w.writeframes(x.tobytes())

    def test_original_estereo_intacto_e_veto_final_mesmo_com_cauda(self):
        motor.salvar(self.p/"previa.wav", np.r_[np.zeros(4*motor.SR), np.ones(2*motor.SR)*.1])
        arq = mixagem.montar(self.p, self.p/"source_44k.wav", self.p/"fundo.wav",
                             [segmento(inicio=4., fim=5.2)], [dict(id="A", audio=True)], 1., [(5.2,6.)])
        with wave.open(str(arq)) as w:
            y = np.frombuffer(w.readframes(w.getnframes()), "<i2").reshape(-1,2)
        self.assertTrue(np.array_equal(y[:4*44100], self.origem[:4*44100]))
        self.assertTrue(np.array_equal(y[round(5.2*44100):], self.origem[round(5.2*44100):]))
        self.assertTrue(np.all(y[5*44100] > 1000))

    def test_so_canto_sem_tts_sem_legenda_e_com_video_inteiro(self):
        projeto = self.p/"projeto"
        projeto.mkdir()
        for nome in ["source_44k.wav","fundo.wav","previa.wav"]:
            (self.p/nome).rename(projeto/nome)
        (projeto/"project.json").write_text(json.dumps(dict(separated=True, voice_path="previa.wav",
                                                          background_path="fundo.wav")))
        (projeto/"segments.json").write_text(json.dumps([segmento(kind="singing")]))
        video = self.p/"video.mp4"
        motor.ff("-f","lavfi","-i","color=size=64x64:rate=2:duration=6","-i",projeto/"source_44k.wav",
                 "-c:v","mpeg4","-c:a","aac",video)
        out = self.p/"saida"
        a = completo.parser().parse_args([str(projeto),str(out),"--video",str(video)])
        with patch("completo.executar", side_effect=AssertionError):
            self.assertEqual(completo.rodar(a),0)
        self.assertEqual((out/"dublado.pt-BR.srt").read_bytes(), b"")
        self.assertGreater(len(motor.ler(out/"dublado.pt-BR.mp4")), 5.95*motor.SR)
        with wave.open(str(out/"dublagem.wav")) as w:
            self.assertEqual(w.readframes(w.getnframes()), self.origem.tobytes())
