"""Stand-in for the flash_attn package, using PyTorch's built-in attention.

nGPT's model.py imports flash_attn and calls flash_attn_func. Its README says
PyTorch's default attention can be substituted. This module is that
substitution, placed beside model.py so the pinned code runs unmodified and no
FlashAttention build is needed. Needs PyTorch 2.1 or later (the scale argument).
"""
import torch.nn.functional as F


def flash_attn_func(q, k, v, dropout_p=0.0, softmax_scale=None, causal=False,
                    window_size=(-1, -1), alibi_slopes=None, deterministic=False):
    """flash_attn.flash_attn_func for the arguments model.py uses.

    q, k, v and the result are (batch, sequence, heads, head_dim); PyTorch's
    function wants (batch, heads, sequence, head_dim).
    """
    if window_size != (-1, -1) or alibi_slopes is not None:
        raise NotImplementedError("only full causal or non-causal attention is supported")
    y = F.scaled_dot_product_attention(
        q.transpose(1, 2), k.transpose(1, 2), v.transpose(1, 2),
        dropout_p=dropout_p, is_causal=causal, scale=softmax_scale,
    )
    return y.transpose(1, 2)


def flash_attn_qkvpacked_func(*args, **kwargs):
    raise NotImplementedError("model.py imports this name but never calls it")
