"""Progressive nonlinear columns over frozen language-model hidden states."""
from pathlib import Path
import torch
from torch import nn


class Column(nn.Module):
    def __init__(self, hidden, width, parents=()):
        super().__init__()
        self.hidden = hidden
        self.width = width
        self.parents = nn.ModuleList(parents).requires_grad_(False)
        self.down = nn.Linear(hidden, width)
        self.lateral = nn.ModuleList(nn.Linear(p.width, width, bias=False) for p in parents)
        self.up = nn.Linear(width, hidden, bias=False)
        nn.init.zeros_(self.up.weight)

    def features(self, hidden):
        activation = self.down(hidden)
        for parent, transfer in zip(self.parents, self.lateral):
            with torch.no_grad():
                previous = parent.features(hidden)
            activation = activation + transfer(previous)
        return torch.tanh(activation)

    def forward(self, hidden):
        delta = self.up(self.features(hidden.to(self.down.weight.dtype)))
        return hidden + delta.to(hidden.dtype)

    def layout(self):
        return (self.hidden, self.width, [parent.layout() for parent in self.parents])


def build(layout):
    hidden, width, parents = layout
    return Column(hidden, width, [build(p) for p in parents])


def load(path):
    record = torch.load(Path(path) / "pnn.pt", weights_only=True, map_location="cpu")
    column = build(record["layout"])
    column.load_state_dict(record["weights"])
    return column


def attach(base, column):
    base.requires_grad_(False)
    head = base.get_output_embeddings()
    base.add_module("pnn_column", column.to(head.weight.device))
    head.register_forward_pre_hook(lambda module, args: (column(args[0]), *args[1:]))
    return base


def save(column, path):
    path.mkdir(parents=True, exist_ok=True)
    torch.save({"layout":column.layout(), "weights":column.state_dict()}, path / "pnn.pt")
