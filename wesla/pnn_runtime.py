"""Serve an installed progressive column on its matching Transformers base."""
from functools import lru_cache
import torch
from transformers import AutoModelForCausalLM, AutoTokenizer, TextStreamer
from trainer.pnn import attach, load
from .activity import answer_sink, checkpoint
from .llm import Generation


@lru_cache(maxsize=1)
def _load(base_name, path):
    tokenizer = AutoTokenizer.from_pretrained(base_name)
    model = AutoModelForCausalLM.from_pretrained(base_name)
    return tokenizer, attach(model, load(path)).eval()


@torch.inference_mode()
def generate(base_name, path, messages, model, max_tokens=512, temperature=0.2, want_logprobs=False):
    tok, net = _load(base_name, path)
    prompt = tok.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
    inputs = tok(prompt, return_tensors="pt", add_special_tokens=False)
    class Output(TextStreamer):
        def on_finalized_text(self, text, stream_end=False):
            checkpoint()
            if text and (emit := answer_sink.get()):
                emit({"delta":text})
    tokens = net.generate(**inputs, max_new_tokens=max_tokens, do_sample=False,
                          streamer=Output(tok, skip_prompt=True, skip_special_tokens=True),
                          pad_token_id=tok.eos_token_id, return_dict_in_generate=True, output_scores=want_logprobs)
    answer = tok.decode(tokens.sequences[0, inputs.input_ids.shape[1]:], skip_special_tokens=True)
    entropy = None
    if want_logprobs and tokens.scores:
        logits = torch.stack([score[0].topk(min(5, score.shape[-1])).values for score in tokens.scores])
        probs = logits.float().softmax(dim=-1)
        entropy = float(-(probs * probs.clamp_min(1e-20).log()).sum(-1).mean())
    return Generation(answer, "pnn", model, entropy)
