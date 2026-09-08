
# For CHASE 2027 Reviewers
Reproduction steps are provided at the bottom of this README file. Complete reproduction of the paper "Is It Correct to Be Unsafe? Automatic Verification of Repository Coding Rules in LLM Rust Benchmarks" requires this library and the [reproduction package](https://dataverse.harvard.edu/previewurl.xhtml?token=488794be-1caa-4c55-aece-3b9f3e4c1507).

Comprehensive instructions for reproducing study results can be found in the README.txt in the root of the reproduction package. 

## SWE-Bench Multilingual Evaluation Harness with UBCheck Evaluation

### 🚀 Set Up (Documentation from from [original SWE-Bench Documentation](https://github.com/SWE-bench/SWE-bench/blob/main/README.md))
Follow the instructions in the [Docker setup guide](https://docs.docker.com/engine/install/) to install Docker on your machine.
If you're setting up on Linux, we recommend seeing the [post-installation steps](https://docs.docker.com/engine/install/linux-postinstall/) as well.

First, install the UBCheck SWE-Bench harness from the [anonymized repo](https://dataverse.harvard.edu/previewurl.xhtml?token=c6b99398-d400-4e81-a679-eef2df9324fb). This link will be changed to a public GitHub repository upon publication. 

Finally, to build SWE-bench from source, follow these steps:
```bash
cd SWE-bench
pip install -e .
```

NOTE: you must have write permissions within your machine's Docker group to execute this program

Test your installation by running:
```bash
python -m swebench.harness.run_evaluation \
    --predictions_path gold \
    --max_workers 1 \
    --instance_ids sympy__sympy-20590 \
    --run_id validate-gold
```
> [!NOTE]
> If using a MacOS M-series or other ARM-based systems, add `--namespace ''` to the above script.
> By default, the evaluation script pulls images (built for Linux) from [DockerHub](https://hub.docker.com/u/swebench).
> Adding `--namespace ''` will cause evaluation images to be built locally instead.

### 💽 UBCheck Usage
```bash
# LLM-judge mode (recommended)
export OPENAI_API_KEY=sk-...
tools/run_ub_pipeline.sh \
    --dataset_name user/dataset  \
    --predictions model_under_test_preds.jsonl \
    --judge llm \
```

# Reproduction Steps 

1. Download reproduction package: https://dataverse.harvard.edu/previewurl.xhtml?token=488794be-1caa-4c55-aece-3b9f3e4c1507

2. From this directory's root, follow the execution commands specified in the readme.txt file within each "_repro" subdirectory of the reproduction package.

> [!WARNING]
> SWE-bench evaluation can be resource intensive
> We recommend running on an `x86_64` machine with at least 240GB of free storage, 16GB of RAM, and 8 CPU cores.
> We recommend using fewer than `min(0.75 * os.cpu_count(), 24)` for `--max_workers`.
>
> If running with Docker desktop, make sure to increase your virtual disk space to ~120 free GB. Set max_workers to be consistent with the above for the CPUs available to Docker.
>
> Support for `arm64` machines is experimental.
