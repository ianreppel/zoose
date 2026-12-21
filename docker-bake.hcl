// One build graph for every Zoose image. `docker buildx bake --load` builds the targets
// in parallel, and each flavour pulls only its own base stage, so nothing waits on a
// published image or on a hand-ordered list of commands.
//
//   docker buildx bake --load              // the four images
//   docker buildx bake --load quantum      // one image, base built as a dependency
//
// PREFIX and TAG come from the environment (build_docker.sh sources .env first).

variable "PREFIX" {
  default = "databaseline/zoose"
}

// A bare `docker buildx bake` tags :local on purpose. Releases come from .env through
// build_docker.sh, so no stale version number can reach a real tag by accident.
variable "TAG" {
  default = "local"
}

group "default" {
  targets = ["base", "pytorch", "quantum", "geo"]
}

target "_common" {
  dockerfile = "Dockerfile"
  context    = "."
}

target "base" {
  inherits = ["_common"]
  target   = "base"
  tags     = ["${PREFIX}-base:${TAG}", "${PREFIX}-base:latest"]
}

target "pytorch" {
  inherits = ["_common"]
  target   = "pytorch"
  tags     = ["${PREFIX}-pytorch:${TAG}", "${PREFIX}-pytorch:latest"]
}

target "quantum" {
  inherits = ["_common"]
  target   = "quantum"
  tags     = ["${PREFIX}-quantum:${TAG}", "${PREFIX}-quantum:latest"]
}

target "geo" {
  inherits = ["_common"]
  target   = "geo"
  tags     = ["${PREFIX}-geo:${TAG}", "${PREFIX}-geo:latest"]
}




