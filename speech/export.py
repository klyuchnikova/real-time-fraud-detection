import argparse
import io
import json
import tarfile
from pathlib import Path

import numpy as np
import torch
import yaml
from nemo.collections.asr.modules import ConformerEncoder, ConvASRDecoder
from nemo.core.classes.common import typecheck


class DictationModel(torch.nn.Module):
    def __init__(self, cfg):
        super().__init__()
        encoder = dict(cfg["encoder"])
        decoder = dict(cfg["aux_ctc"]["decoder"])
        encoder.pop("_target_")
        decoder.pop("_target_")
        self.encoder = ConformerEncoder(**encoder)
        self.ctc_decoder = ConvASRDecoder(**decoder)

    def forward(self, mel, length):
        encoded, steps = self.encoder(audio_signal=mel, length=length)
        return self.ctc_decoder(encoder_output=encoded).argmax(dim=-1), steps


def export(checkpoint, destination):
    with tarfile.open(checkpoint) as archive:
        cfg = yaml.safe_load(archive.extractfile("./model_config.yaml"))
        weights = torch.load(
            io.BytesIO(archive.extractfile("./model_weights.ckpt").read()),
            map_location="cpu",
            weights_only=True,
        )
    model = DictationModel(cfg).eval()
    model.load_state_dict({k: weights[k] for k in model.state_dict()})
    destination.mkdir(parents=True, exist_ok=True)
    np.savez(
        destination / "frontend.npz",
        window=weights["preprocessor.featurizer.window"].numpy(),
        filters=weights["preprocessor.featurizer.fb"].numpy()[0],
    )
    (destination / "vocab.json").write_text(
        json.dumps(cfg["aux_ctc"]["decoder"]["vocabulary"], ensure_ascii=False)
    )
    torch.set_num_threads(2)
    with typecheck.disable_checks(), torch.inference_mode():
        torch.onnx.export(
            model,
            (torch.zeros(1, 80, 201), torch.tensor([200])),
            str(destination / "ctc.onnx"),
            input_names=["mel", "length"],
            output_names=["ids", "steps"],
            opset_version=17,
            dynamo=False,
            dynamic_axes={"mel": {2: "frames"}, "ids": {1: "encoded_frames"}},
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("checkpoint", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    export(args.checkpoint, args.destination)
