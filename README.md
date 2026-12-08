# AWS Architecture Patterns

Plain explanations of how to design workloads on AWS: the options each service gives you, the trade-offs between them, and diagrams of the common layouts.

Each service has its own folder. Inside it, each topic is a folder with a README and its diagrams. The guides explain choices; they are not step-by-step labs.

## Services

| Service | Topics |
|---------|--------|
| [Amazon EKS](eks/README.md) | [Deployment architectures](eks/deployment-architectures/README.md) · [Networking](eks/networking/README.md) · [Storage](eks/storage/README.md) · [Security](eks/security/README.md) |
| [Amazon ECS](ecs/README.md) | [Deployment architectures](ecs/deployment-architectures/README.md) · [Networking](ecs/networking/README.md) · [Storage](ecs/storage/README.md) · [Security](ecs/security/README.md) |
| [AWS Lambda](lambda/README.md) | [Deployment architectures](lambda/deployment-architectures/README.md) · [Networking](lambda/networking/README.md) · [Storage](lambda/storage/README.md) · [Security](lambda/security/README.md) |

## Layout

```
.
├── README.md                     # this index
├── eks/
│   ├── README.md                 # service overview and topic index
│   ├── deployment-architectures/
│   │   ├── README.md
│   │   └── diagrams/
│   │       └── eks-multi-region.drawio.svg
│   ├── networking/
│   ├── storage/
│   └── security/
├── ecs/                          # same shape as eks/
├── lambda/                       # same shape as eks/
└── scripts/
    └── check-diagrams.py         # checks images exist and are editable
```

## Adding a service

1. Create a top-level folder named after the service, for example `ecs/`.
2. Add `ecs/README.md` with a short overview and a table of its topics.
3. Add one folder per topic, each with a `README.md` and a `diagrams/` folder. Save diagrams as `.drawio.svg` (see below) and embed them in the README.
4. Add a row to the Services table above.

Each topic README follows the same shape: what the decision is, the options, a comparison table, and a short "how to choose" section.

## Diagrams

Every diagram is a `.drawio.svg` file built with [draw.io](https://www.drawio.com/) and the official AWS architecture icons (the `mxgraph.aws4` library). The file is an SVG image with the draw.io diagram embedded inside it, so:

- GitHub renders it like any image.
- You can open the same file in draw.io desktop, [app.diagrams.net](https://app.diagrams.net/) or the VS Code Draw.io Integration extension, edit it, and save. There is no separate source file to keep in sync.

The diagrams follow the AWS reference architecture style: a title, AWS Cloud and Region boundaries, service icons in coloured category cards, numbered steps, and a "How it works" legend.

Run the check before committing:

```
python3 scripts/check-diagrams.py
```

It fails if a README points to a missing image or a `.drawio.svg` has lost its embedded diagram. The same check runs in GitHub Actions on every push.

## Accuracy

AWS changes quickly. These guides reflect AWS as of December 2026. If something is out of date, open an issue or a pull request.

## License

[MIT](LICENSE)
