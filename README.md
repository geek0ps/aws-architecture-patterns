# AWS Architecture Patterns

Plain explanations of how to design workloads on AWS: the options each service gives you, the trade-offs between them, and diagrams of the common layouts.

Each service has its own folder. Inside it, each topic is a folder with a README and its diagrams. The guides explain choices; they are not step-by-step labs.

## Services

| Service | Topics |
|---------|--------|
| [Amazon EKS](eks/README.md) | [Deployment architectures](eks/deployment-architectures/README.md) · [Networking](eks/networking/README.md) · [Storage](eks/storage/README.md) · [Security](eks/security/README.md) |

Planned: Amazon ECS, AWS Lambda.

## Layout

```
.
├── README.md                     # this index
├── eks/
│   ├── README.md                 # service overview and topic index
│   ├── deployment-architectures/
│   │   ├── README.md
│   │   └── diagrams/
│   ├── networking/
│   ├── storage/
│   └── security/
├── ecs/                          # planned
└── lambda/                       # planned
```

## Adding a service

1. Create a top-level folder named after the service, for example `ecs/`.
2. Add `ecs/README.md` with a short overview and a table of its topics.
3. Add one folder per topic, each with a `README.md` and a `diagrams/` folder. Put diagrams in as SVG and embed them in the README.
4. Add a row to the Services table above.

Each topic README follows the same shape: what the decision is, the options, a comparison table, and a short "how to choose" section.

## Diagrams

The diagrams are plain SVG files, so they render on GitHub and diff cleanly. Colours follow the AWS architecture icon palette. Edit them in any text editor or open them in a vector editor such as Inkscape or draw.io.

## Accuracy

AWS changes quickly. These guides reflect AWS as of December 2026. If something is out of date, open an issue or a pull request.

## License

[MIT](LICENSE)
