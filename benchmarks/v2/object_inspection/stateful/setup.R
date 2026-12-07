counts <- Matrix::sparseMatrix(i=c(1,2,1,2,1,2,1,2), j=rep(1:4, each=2),
  x=c(4,1,2,6,7,3,1,8), dimnames=list(c("f1","f2"), paste0("c",1:4)))
meta <- data.frame(group=factor(c("treated","control","treated","control")),
                   row.names=c("c4","c1","c2","c3"))
weights <- data.frame(feature=c("f2","f1"), weight=c(2,3))
