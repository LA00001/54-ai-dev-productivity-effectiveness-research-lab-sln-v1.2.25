from __future__ import annotations
import json, sys, time, gc, os, traceback


def emit(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + '\n')
    sys.stdout.flush()


def main():
    try:
        import torch
        import torch_directml
        from transformers import AutoModelForCausalLM, AutoTokenizer
        device = torch_directml.device()
        runtime = {
            'python': sys.executable, 'pid': os.getpid(), 'torch': torch.__version__,
            'torch_directml': getattr(torch_directml, '__version__', None),
            'device': str(device), 'backend': 'directml'
        }
        emit({'ok': True, 'event': 'worker_ready', 'runtime': runtime})
    except Exception as e:
        emit({'ok': False, 'error': f'{type(e).__name__}: {e}', 'traceback': traceback.format_exc()})
        return
    model = None
    tokenizer = None
    loaded_id = None
    while True:
        line = sys.stdin.readline()
        if not line:
            break
        req = {}
        request_id = None
        correlation_id = None
        try:
            req = json.loads(line)
            request_id = req.get('request_id')
            correlation_id = req.get('correlation_id')
            cmd = req.get('cmd')
            if cmd == 'shutdown':
                emit({'ok': True, 'event': 'shutdown', 'request_id': request_id})
                break
            if cmd == 'load':
                mid = str(req.get('model') or 'HuggingFaceTB/SmolLM2-135M-Instruct')
                allow = bool(req.get('allow_download', False))
                if loaded_id != mid or model is None:
                    model = None
                    tokenizer = None
                    gc.collect()
                    kwargs = {'local_files_only': not allow}
                    tokenizer = AutoTokenizer.from_pretrained(mid, **kwargs)
                    model = AutoModelForCausalLM.from_pretrained(mid, **kwargs)
                    model.to(device)
                    model.eval()
                    loaded_id = mid
                emit({'ok': True, 'event': 'loaded', 'model': loaded_id, 'runtime': runtime, 'request_id': request_id})
                continue
            if cmd == 'generate_many':
                mid = str(req.get('model') or loaded_id or '')
                if model is None or loaded_id != mid:
                    raise RuntimeError('model_not_loaded')
                prompts = list(map(str, req.get('prompts') or []))
                mx = max(16, min(int(req.get('max_new_tokens') or 220), 768))
                max_time = max(15.0, min(float(req.get('generation_timeout_s') or 120), 900.0))
                rows = []
                for prompt in prompts:
                    started = time.perf_counter()
                    rendered = prompt
                    if hasattr(tokenizer, 'apply_chat_template') and getattr(tokenizer, 'chat_template', None):
                        rendered = tokenizer.apply_chat_template([{'role': 'user', 'content': prompt}], tokenize=False, add_generation_prompt=True)
                    enc = {k: v.to(device) for k, v in tokenizer(rendered, return_tensors='pt').items()}
                    plen = int(enc['input_ids'].shape[-1])
                    try:
                        with torch.no_grad():
                            out = model.generate(**enc, max_new_tokens=mx, do_sample=False, pad_token_id=tokenizer.eos_token_id, max_time=max_time)
                        gen = out[0][plen:].detach().cpu()
                        text = tokenizer.decode(gen, skip_special_tokens=True)
                        err = None
                        ct = int(gen.shape[-1])
                    except Exception as e:
                        text = ''
                        err = f'{type(e).__name__}: {e}'
                        ct = None
                    rows.append({
                        'text': text, 'latency_ms': (time.perf_counter() - started) * 1000,
                        'provider': 'transformers', 'model': loaded_id, 'error': err,
                        'prompt_tokens': plen, 'completion_tokens': ct, 'runtime': runtime,
                        'correlation_id': correlation_id,
                    })
                emit({
                    'ok': True, 'event': 'generated', 'model': loaded_id, 'results': rows,
                    'request_id': request_id, 'correlation_id': correlation_id,
                })
                continue
            emit({'ok': False, 'error': 'unsupported_command', 'request_id': request_id, 'correlation_id': correlation_id})
        except Exception as e:
            emit({
                'ok': False, 'error': f'{type(e).__name__}: {e}', 'traceback': traceback.format_exc(),
                'request_id': request_id, 'correlation_id': correlation_id,
            })


if __name__ == '__main__':
    main()
