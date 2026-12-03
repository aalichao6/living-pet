"""Inference-only PANNs Cnn6, adapted from qiuqiangkong/audioset_tagging_cnn.

Upstream MIT license: https://github.com/qiuqiangkong/audioset_tagging_cnn
Copyright (c) 2019 Qiuqiang Kong. See THIRD_PARTY_LICENSE.txt.
Training augmentation/dropout are omitted (identities in eval mode).
"""
import torch
from torch import nn
from torch.nn import functional as F
from torchlibrosa.stft import Spectrogram, LogmelFilterBank


class ConvBlock5x5(nn.Module):
    def __init__(self, incoming, outgoing):
        super().__init__()
        self.conv1 = nn.Conv2d(incoming, outgoing, 5, padding=2, bias=False)
        self.bn1 = nn.BatchNorm2d(outgoing)

    def forward(self, x):
        return F.avg_pool2d(F.relu_(self.bn1(self.conv1(x))), (2, 2))


class Cnn6(nn.Module):
    def __init__(self):
        super().__init__()
        self.spectrogram_extractor = Spectrogram(
            n_fft=1024, hop_length=320, win_length=1024, window='hann',
            center=True, pad_mode='reflect', freeze_parameters=True)
        self.logmel_extractor = LogmelFilterBank(
            sr=32000, n_fft=1024, n_mels=64, fmin=50, fmax=14000,
            ref=1.0, amin=1e-10, top_db=None, freeze_parameters=True)
        self.bn0 = nn.BatchNorm2d(64)
        for i, (incoming, outgoing) in enumerate([(1, 64), (64, 128), (128, 256), (256, 512)], 1):
            setattr(self, f'conv_block{i}', ConvBlock5x5(incoming, outgoing))
        self.fc1 = nn.Linear(512, 512)
        self.fc_audioset = nn.Linear(512, 527)

    def forward(self, x):
        x = self.logmel_extractor(self.spectrogram_extractor(x))
        x = self.bn0(x.transpose(1, 3)).transpose(1, 3)
        for i in range(1, 5):
            x = getattr(self, f'conv_block{i}')(x)
        x = x.mean(dim=3)
        x = x.max(dim=2).values + x.mean(dim=2)
        return torch.sigmoid(self.fc_audioset(F.relu_(self.fc1(x))))
