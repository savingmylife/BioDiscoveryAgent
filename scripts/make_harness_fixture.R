# Synthetic sample-level composition fixture for scientific workflow regression tests.
args <- commandArgs(trailingOnly = TRUE)
if (length(args) != 1L || file.exists(args[1L])) stop("Provide a new output .rds path.")
set.seed(15)
counts <- matrix(rpois(60L * 1200L, 2), 60L,
                 dimnames = list(paste0("g", 1:60), paste0("c", 1:1200)))
object <- SeuratObject::CreateSeuratObject(counts)
object$unit <- rep(paste0("s", 1:12), each = 100L)
object$condition <- rep(c("control", "treated"), each = 600L)
object$celltype <- unlist(lapply(c(18:23, 48:53), function(n) {
  rep(c("Alpha", "Beta"), c(n, 100L - n))
}))
saveRDS(object, args[1L])
