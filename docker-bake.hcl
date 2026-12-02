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

variable "TAG" {
  default = "6.0.0"
}

// CI layer cache: .github/workflows/pull.yml and merge.yml set ZOOSE_CI_CACHE=1
// (they also create the docker-container builder the gha backend needs), so every
// run imports and re-exports the build layers. A local build leaves the variable
// unset and stays cache-free.
variable "ZOOSE_CI_CACHE" {
  default = ""
}

group "default" {
  targets = ["base", "pytorch", "quantum", "geo"]
}

target "_common" {
  dockerfile = "Dockerfile"
  context    = "."
}

target "base" {
  inherits   = ["_common"]
  target     = "base"
  tags       = ["${PREFIX}-base:${TAG}", "${PREFIX}-base:latest"]
  cache-from = ZOOSE_CI_CACHE == "1" ? [{ type = "gha" }] : []
  cache-to   = ZOOSE_CI_CACHE == "1" ? [{ type = "gha", mode = "max" }] : []
}

target "pytorch" {
  inherits   = ["_common"]
  target     = "pytorch"
  tags       = ["${PREFIX}-pytorch:${TAG}", "${PREFIX}-pytorch:latest"]
  cache-from = ZOOSE_CI_CACHE == "1" ? [{ type = "gha" }] : []
  cache-to   = ZOOSE_CI_CACHE == "1" ? [{ type = "gha", mode = "max" }] : []
}

target "quantum" {
  inherits   = ["_common"]
  target     = "quantum"
  tags       = ["${PREFIX}-quantum:${TAG}", "${PREFIX}-quantum:latest"]
  cache-from = ZOOSE_CI_CACHE == "1" ? [{ type = "gha" }] : []
  cache-to   = ZOOSE_CI_CACHE == "1" ? [{ type = "gha", mode = "max" }] : []
}

target "geo" {
  inherits   = ["_common"]
  target     = "geo"
  tags       = ["${PREFIX}-geo:${TAG}", "${PREFIX}-geo:latest"]
  cache-from = ZOOSE_CI_CACHE == "1" ? [{ type = "gha" }] : []
  cache-to   = ZOOSE_CI_CACHE == "1" ? [{ type = "gha", mode = "max" }] : []
}
