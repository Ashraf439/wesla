"""Offline progressive-adapter training, frozen transfer and serving regression."""
import torch
from tokenizers import Tokenizer
from tokenizers.models import WordLevel
from tokenizers.pre_tokenizers import Whitespace
from transformers import LlamaConfig, LlamaForCausalLM, PreTrainedTokenizerFast

from trainer import pnn
from trainer.lora_ops import train_lora
from wesla.pnn_runtime import generate


def test_progressive_training_and_serving(tmp_path):
    vocab = {"[UNK]":0, "[EOS]":1, "a":2, "sample":3, "text":4}
    tokenizer = Tokenizer(WordLevel(vocab, unk_token="[UNK]"))
    tokenizer.pre_tokenizer = Whitespace()
    tok = PreTrainedTokenizerFast(tokenizer_object=tokenizer, unk_token="[UNK]", eos_token="[EOS]", pad_token="[EOS]")
    tok.chat_template = "{% for m in messages %}{{ m.content }} {% endfor %}"
    base = LlamaForCausalLM(LlamaConfig(vocab_size=5, hidden_size=16, intermediate_size=32,
                                       num_hidden_layers=1, num_attention_heads=2, num_key_value_heads=2))
    base_path = tmp_path / "base"
    base.save_pretrained(base_path)
    tok.save_pretrained(base_path)
    parent = pnn.Column(16, 4)
    child = pnn.Column(16, 3, [parent])
    frozen = {n:t.clone() for n,t in parent.state_dict().items()}
    model = pnn.attach(base, child)
    train_lora(model, tok, ["a sample text"], ewc=None, lam=0, frozen_rank=0,
               epochs=2, lr=.01, bs=1, grad_accum=1, max_len=12, device="cpu")
    assert torch.count_nonzero(child.up.weight)
    assert all(torch.equal(t, frozen[n]) for n,t in parent.state_dict().items())
    path = tmp_path / "col"
    pnn.save(child, path)
    sample = torch.randn(1, 3, 16)
    torch.testing.assert_close(child(sample), pnn.load(path)(sample))
    answer = generate(str(base_path), path, [{"role":"user","content":"a sample"}], "test",
                      max_tokens=2, want_logprobs=True)
    assert answer.provider == "pnn" and answer.mean_entropy is not None

    # Exercise the production queue, import and model-dispatch entry points offline.
    import json
    from trainer.train import main
    from test_agent_and_trainer import make_agent
    work = tmp_path / "run"
    queue = tmp_path / "examples.jsonl"
    agent = make_agent(tmp_path / "runtime", [])
    vec = agent.embedder.embed(["a sample"])[0].tolist()
    queue.write_text(json.dumps({"kind":"learn","memory_id":-1,"text":"a sample text","vec":vec}))
    general = tmp_path / "general.txt"
    general.write_text("a sample text " * 20)
    report = main(["--queue", str(queue), "--base-model", str(base_path), "--workdir", str(work),
                   "--general-eval", str(general), "--epochs", "1", "--min-items", "1",
                   "--min-new-items", "1", "--delta-ppl", "10", "--rank", "4"])
    assert report["accepted"] == [-1]
    agent.sync_training_results(work)
    key, _ = agent.adapters.model_for("a sample")
    assert key.startswith("pnn:")
    assert agent.llm.chat([{"role":"user","content":"a sample"}], model=key, max_tokens=2).provider == "pnn"
