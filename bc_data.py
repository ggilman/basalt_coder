# Basalt model data: the variant table, per-model KV/quant choices, context
# ladder and Basalt defaults. Consumed by bc_engine.BasaltAdapter and the
# shared localcode_lib UI/grading code.
#
# Sizes and pack names verified against the Hugging Face repos on 2026-12-10:
#   jesdga/Qwen3.8-Flash-Next-Basalt      (11 packs; DQ6_K is Basalt's default)
#   jesdga/Qwen4-35B-A3B-Basalt           (NVFP4 default + MXFP8 8-bit)
#   jesdga/Qwen3.8-27B-Basalt             (QUASAR-NVFP4)
#   jesdga/DeepSeek-V4.1-Flash-1017-Basalt (UD-IQ1_M default; STQ community packs
#                                           need 121-192 GB of system RAM)
#
# Variant fields (shared grading code): family, model, title, repo, pack_file,
# file_size, download_gb, min_ram_gb, min_vram_mib, quality, quality_word,
# speed_tok_s/prompt_tok_s (None when the engine publishes no figure for the
# build), budget (part of the experts stream from the SSD below ~80 GB RAM).

# Basalt's own default is 8080, but this machine runs something else there,
# so basalt_coder defaults to 8082 (the setup menu can still change it).
DEFAULT_PORT = 8082

FAMILY_FLASH_NEXT = "flash-next"
FAMILY_QWEN4 = "qwen4"
FAMILY_QWEN38_27B = "qwen38-27b"
FAMILY_DEEPSEEK41 = "deepseek41"

REPO_FLASH_NEXT = "jesdga/Qwen3.8-Flash-Next-Basalt"
REPO_QWEN4 = "jesdga/Qwen4-35B-A3B-Basalt"
REPO_QWEN38_27B = "jesdga/Qwen3.8-27B-Basalt"
REPO_DEEPSEEK41 = "jesdga/DeepSeek-V4.1-Flash-1017-Basalt"

GIB = 1024 ** 3

VARIANTS = [
    # --- Qwen3.8-Flash-Next: Basalt's headline model, 262K context -----------
    {
        "family": FAMILY_FLASH_NEXT,
        "model": "NVFP4-DQ6_K",
        "title": "Qwen3.8-Flash-Next NVFP4-DQ6_K (Basalt's default pack, 122.6 GB)",
        "repo": REPO_FLASH_NEXT,
        "pack_file": "Qwen3.8-FN-NVFP4-DQ6_K.basalt",
        "file_size": 131681979197,
        "download_gb": 122.6,
        "min_ram_gb": 32,
        "min_vram_mib": 0,          # experts the card cannot hold live in RAM (resident-experts)
        "budget": True,             # below ~80 GB RAM part of the experts read from the SSD
        "quality": 95,
        "quality_word": "best",
        "speed_tok_s": None,        # no published RTX 5070-class figure for this pack
        "prompt_tok_s": None,
    },
    # --- Qwen4-35B-A3B: the compact family, 1M context ------------------------
    {
        "family": FAMILY_QWEN4,
        "model": "NVFP4",
        "title": "Qwen4-35B-A3B NVFP4 (Basalt's default pack, 32.0 GB, built for 16 GB cards)",
        "repo": REPO_QWEN4,
        "pack_file": "Qwen4-35B-A3B-NVFP4.basalt",
        "file_size": 34384266513,
        "download_gb": 32.0,
        "min_ram_gb": 24,
        "min_vram_mib": 0,          # 16 GB cards are a first-class target; RAM tier holds the rest
        "budget": False,
        "quality": 90,
        "quality_word": "great",
        "speed_tok_s": None,
        "prompt_tok_s": None,
    },
    {
        "family": FAMILY_QWEN4,
        "model": "MXFP8",
        "title": "Qwen4-35B-A3B MXFP8 (8-bit pack, 57.6 GB, closer to BF16; one card only)",
        "repo": REPO_QWEN4,
        "pack_file": "Qwen4-35B-A3B-MXFP8.basalt",
        "file_size": 61871688510,
        "download_gb": 57.6,
        "min_ram_gb": 32,
        "min_vram_mib": 0,
        "budget": True,             # a card that cannot hold the experts streams them per prompt
        "quality": 94,
        "quality_word": "best",
        "speed_tok_s": None,
        "prompt_tok_s": None,
    },
    # --- Qwen3.8-27B: dense, 262K context -------------------------------------
    {
        "family": FAMILY_QWEN38_27B,
        "model": "QUASAR-NVFP4",
        "title": "Qwen3.8-27B QUASAR-NVFP4 (dense 27B, 19.7 GB; ~16 GB card with the drafter)",
        "repo": REPO_QWEN38_27B,
        "pack_file": "Qwen3.8-27B-QUASAR-NVFP4.basalt",
        "file_size": 21149505930,
        "download_gb": 19.7,
        "min_ram_gb": 8,            # 2.4 GiB token embedding is page-locked RAM + KV
        "min_vram_mib": 14336,      # 14 GB without the drafter; 16 GB with it (tight)
        "budget": False,
        "quality": 88,
        "quality_word": "great+",
        "speed_tok_s": None,
        "prompt_tok_s": None,
    },
    # --- DeepSeek-V4.1-Flash: the giant, 1M context ---------------------------
    {
        "family": FAMILY_DEEPSEEK41,
        "model": "UD-IQ1_M",
        "title": "DeepSeek-V4.1-Flash UD-IQ1_M (242 GB; needs 121+ GB of system RAM)",
        "repo": REPO_DEEPSEEK41,
        "pack_file": "DeepSeek-V4.1-Flash-1017-UD-IQ1_M.basalt",
        "file_size": 259973824987,
        "download_gb": 242.1,
        "min_ram_gb": 121,          # Basalt's own measured config: 121 GiB RAM + 16 GB card
        "min_vram_mib": 0,
        "budget": True,
        "quality": 97,
        "quality_word": "best",
        "speed_tok_s": None,
        "prompt_tok_s": None,
    },
]

# trained context per family (tokens); past these Basalt rope-extends (YaRN)
TRAINED_CONTEXT_BY_FAMILY = {
    FAMILY_FLASH_NEXT: 262144,
    FAMILY_QWEN4: 1048576,
    FAMILY_QWEN38_27B: 262144,
    FAMILY_DEEPSEEK41: 1048576,
}


def variant_trained_context(variant):
    return TRAINED_CONTEXT_BY_FAMILY.get(variant.get("family"), 262144)


# KV cache choices per family. Values are Basalt's --kv names; the first entry
# of each list is the model's default (Basalt's standard settings). Bytes per
# position/cell come from Basalt's configuration docs (2026-12): qwen4exp
# cells are 2048 B at fp16, int8 1056, k8v4 816, k8v5 928; DeepSeek 920 B at
# fp8, 3200 at fp16; the dense 27B 33 KiB at int8, 66 KiB at fp16, 29 KiB at
# k8v5. nvfp4/q4_0 are ~half of int8.
KV_CHOICES_BY_FAMILY = {
    FAMILY_FLASH_NEXT: [
        ("fp16", "fp16 (Basalt default)"),
        ("int8", "int8 (halves VRAM)"),
        ("nvfp4", "nvfp4 (4-bit, ~quarter of fp16)"),
        ("q4_0", "q4_0 (4-bit, smallest)"),
        ("k8v4", "k8v4 (8-bit K, 4-bit V)"),
        ("k8v5", "k8v5 (experimental, 45% of fp16)"),
    ],
    FAMILY_QWEN4: [
        ("fp16", "fp16 (Basalt default)"),
        ("int8", "int8 (recommended for Qwen4)"),
        ("nvfp4", "nvfp4 (4-bit, ~quarter of fp16)"),
    ],
    FAMILY_QWEN38_27B: [
        ("fp16", "fp16 (Basalt default)"),
        ("int8", "int8 (half of fp16 per position)"),
        ("nvfp4", "nvfp4 (about a quarter of fp16)"),
        ("k8v5", "k8v5 (experimental)"),
    ],
    FAMILY_DEEPSEEK41: [
        ("fp8", "fp8 (Basalt default, the model's reference rounding)"),
        ("fp16", "fp16 (unrounded, 3.5x the memory)"),
    ],
}

# bytes of KV per context position per KV mode, per family (None = unknown)
KV_BYTES_BY_POSITION = {
    FAMILY_FLASH_NEXT: {"fp16": 2048, "int8": 1056, "nvfp4": 560,
                        "q4_0": 600, "k8v4": 816, "k8v5": 928},
    FAMILY_QWEN4: {"fp16": 2048, "int8": 1056, "nvfp4": 560},
    FAMILY_QWEN38_27B: {"fp16": 67584, "int8": 33792, "nvfp4": 16896, "k8v5": 29696},
    FAMILY_DEEPSEEK41: {"fp8": 920, "fp16": 3200},
}

# context ladder for the setup menu; 0 = Basalt's default (the engine picks 8,192)
CONTEXT_CHOICES = [
    (0, "0 - Basalt default (8192)"),
    (4096, "4096"),
    (8192, "8192"),
    (16384, "16384"),
    (32768, "32768"),
    (65536, "65536"),
    (131072, "131072"),
    (204800, "204800"),
    (262144, "262144"),
    (393216, "393216"),
    (524288, "524288"),
    (1048576, "1048576"),
]


def kv_bytes_per_position(family, kv_quant):
    table = KV_BYTES_BY_POSITION.get(family) or {}
    return table.get(str(kv_quant))


def default_kv_for(variant):
    choices = KV_CHOICES_BY_FAMILY.get(variant.get("family")) or [("fp16", "fp16")]
    return choices[0][0]
