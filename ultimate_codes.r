# ==============================================================================
# 基础风格调色板
# ==============================================================================
library(tidyverse)
library(Seurat)
library(dplyr)
library(CellChat)
library(ggplot2)
library(patchwork)
# NPG风格调色板（Nature Publishing Group）
palette_npg_20 <- c(
  "#E64B35", "#4DBBD5", "#00A087", "#3C5488",
  "#F39B7F", "#8491B4", "#91D1C2", "#DC0000",
  "#7E6148", "#B09C85", "#3B4992", "#EE4C97",
  "#0072B5", "#BC3C29", "#20854E", "#E18727",
  "#7876B1", "#6F99AD", "#FFDC91", "#631879"
)

# 柔和风格调色板
palette_muted_20 <- c(
  "#729ECE", "#FF9E4A", "#67BF5C", "#ED665D",
  "#AD8BC9", "#A8786E", "#ED97CA", "#A2A2A2",
  "#CDCC5D", "#6DCCDA", "#AD8D43", "#76D37E",
  "#E4969A", "#B69530", "#868686", "#CAB2D6",
  "#9C755F", "#FF9896", "#98DF8A", "#C5B0D5"
)

# 鲜艳风格调色板
palette_vivid_20 <- c(
  "#1F77B4", "#FF7F0E", "#2CA02C", "#D62728",
  "#9467BD", "#8C564B", "#E377C2", "#7F7F7F",
  "#BCBD22", "#17BECF", "#AEC7E8", "#FFBB78",
  "#98DF8A", "#FF9896", "#C5B0D5", "#C49C94",
  "#F7B6D2", "#C7C7C7", "#DBDB8D", "#9EDAE5"
)

# 复古风格调色板
palette_retro_20 <- c(
  "#303841", "#D72631", "#A2D5C6", "#0779E4",
  "#FFC93C", "#4C3F98", "#950714", "#B5E5CF",
  "#3F72AF", "#FCE38A", "#2C3E50", "#E74C3C",
  "#ECF0F1", "#3498DB", "#2980B9", "#F39C12",
  "#D35400", "#BDC3C7", "#7F8C8D", "#1ABC9C"
)

palette_classic <- c(
  "#E64B35", "#4DBBD5", "#00A087", "#3C5488",
  "#F39B7F", "#8491B4", "#91D1C2", "#DC0000",
  "#7E6148", "#B09C85", "#BC3C29", "#0072B5",
  "#E18727", "#20854E", "#7876B1", "#6F99AD",
  "#FFDC91", "#EE4C97", "#1F77B4", "#AEC7E8"
)

# 优雅风格调色板
palette_elegant <- c(
  "#66C2A5", "#FC8D62", "#8DA0CB", "#E78AC3",
  "#A6D854", "#FFD92F", "#E5C494", "#B3B3B3",
  "#1B9E77", "#D95F02", "#7570B3", "#E7298A",
  "#66A61E", "#E6AB02", "#A6761D", "#666666",
  "#A6CEE3", "#1F78B4", "#B2DF8A", "#33A02C"
)

# 活力风格调色板
palette_vibrant <- c(
  "#E41A1C", "#377EB8", "#4DAF4A", "#984EA3",
  "#FF7F00", "#FFFF33", "#A65628", "#F781BF",
  "#999999", "#66C2A5", "#FC8D62", "#8DA0CB",
  "#E78AC3", "#A6D854", "#FFD92F", "#E5C494",
  "#B3B3B3", "#8DD3C7", "#FFFFB3", "#BEBADA"
)

# 深邃风格调色板
palette_deep <- c(
  "#1f77b4", "#ff7f0e", "#2ca02c", "#d62728",
  "#9467bd", "#8c564b", "#e377c2", "#7f7f7f",
  "#bcbd22", "#17becf", "#393b79", "#637939",
  "#8c6d31", "#843c39", "#7b4173", "#5254a3",
  "#8ca252", "#bd9e39", "#ad494a", "#a55194"
)

palette_scientific_balanced <- c(
  "#1E3A8A", "#C62828", "#228B22", "#FFB300",
  "#8E44AD", "#17A2B8", "#E64A19", "#546E7A",
  "#7CB342", "#D81B60", "#0288D1", "#8D6E63",
  "#3949AB", "#F77F00", "#00897B", "#6B8E23",
  "#263238", "#B71C1C", "#4FC3F7", "#9CA3AF"
)

# 科学深邃调色板（深色调为主，适合专业学术期刊图表）
palette_scientific_deep <- c(
  "#0B3C5D", "#8E0000", "#006D3C", "#D14900",
  "#5E3C99", "#00695C", "#1A237E", "#BF360C",
  "#556B2F", "#4F8A10", "#0E7C86", "#01579B",
  "#9C0D38", "#6D4C41", "#263238", "#FF8F00",
  "#C21807", "#233B6E", "#2E7D32", "#4B5563"
)


register_arial_font <- function() {
  library(extrafont)
  # 导入系统字体（需要一次性操作）
  font_import(prompt = FALSE) # 可能耗时较长，确认含有 Arial
  loadfonts(device = "pdf")
}

map_legacy_args <- function(dots, mapping, function_name) {
  if (length(dots) == 0) {
    return(list())
  }

  dot_names <- names(dots)
  if (is.null(dot_names) || any(dot_names == "")) {
    stop(function_name, " 不接受未命名的额外参数。")
  }

  unknown_args <- setdiff(dot_names, names(mapping))
  if (length(unknown_args) > 0) {
    stop(
      function_name,
      " 收到未识别的参数: ",
      paste(unknown_args, collapse = ", ")
    )
  }

  normalized_args <- list()
  for (old_name in names(mapping)) {
    if (old_name %in% dot_names) {
      new_name <- unname(mapping[[old_name]])
      normalized_args[[new_name]] <- dots[[old_name]]
    }
  }

  if (length(normalized_args) > 0) {
    warning(
      function_name,
      " 检测到旧参数名，已自动映射到新命名风格：",
      paste(names(normalized_args), collapse = ", "),
      call. = FALSE
    )
  }

  normalized_args
}
# register_arial_font()

# ==============================================================================
# Enrichment Analysis
# ==============================================================================
# 直接用输入基因富集；BP 用 top_n_bp，CC/MF 各取 5；保留你的 ggplot 样式；同时存 PDF+PNG
enrich_go_terms <- function(
    gene_symbols, # 直接用于 enricher 的基因向量（需与 GMT 的基因ID类型一致）
    gmt_file, # 例如 '/home/data/sjchen/gmt/human/c5.go.v2024.1.Hs.entrez.gmt'
    output_prefix,
    plot_dir = "plots",
    table_dir = "tables",
    pvalue_cutoff = 0.05,
    qvalue_cutoff = 0.2,
    top_n_bp = 10, # BP 保留数量
    dpi = 300,
    plot_width = 12,
    plot_height = 10) {
  suppressPackageStartupMessages({
    library(clusterProfiler)
    library(dplyr)
    library(stringr)
    library(forcats)
    library(ggplot2)
  })

  dir.create(plot_dir, showWarnings = FALSE, recursive = TRUE)
  dir.create(table_dir, showWarnings = FALSE, recursive = TRUE)

  ontology_colors <- c(BP = "#66c2a5", CC = "#fc8d62", MF = "#8da0cb")

  # 1) 读 GMT
  term2gene <- read.gmt(gmt_file)

  # 2) 不做ID转换，直接富集
  enrich_res <- tryCatch(
    {
      enricher(
        gene = unique(gene_symbols),
        TERM2GENE = term2gene,
        pvalueCutoff = pvalue_cutoff,
        qvalueCutoff = qvalue_cutoff
      )
    },
    error = function(e) {
      message("富集失败: ", e$message)
      return(NULL)
    }
  )
  if (is.null(enrich_res) || nrow(enrich_res@result) == 0) {
    message("富集结果为空。")
    return(NULL)
  }

  enrichment_results <- enrich_res@result

  # 3) 解析 ONTOLOGY（兼容形如 GOBP_xxx / GOCC_xxx / GOMF_xxx 的ID）
  enrichment_results <- enrichment_results %>%
    mutate(
      ONTOLOGY = sub("^GO", "", sub("_.*", "", ID)), # -> "BP"/"CC"/"MF"
      Description = sub("^GO[A-Z]+_", "", Description) %>%
        str_replace_all("_", " ") %>%
        str_to_sentence() %>%
        stringr::str_wrap(width = 45)
    ) %>%
    filter(ONTOLOGY %in% c("BP", "CC", "MF"))

  if (nrow(enrichment_results) == 0) {
    message("未识别到 BP/CC/MF。")
    return(NULL)
  }

  # 4) 分别取 top：BP = top_n_bp；CC/MF = 5
  bp_df <- enrichment_results %>%
    filter(ONTOLOGY == "BP") %>%
    arrange(p.adjust) %>%
    slice_head(n = top_n_bp)
  cc_df <- enrichment_results %>%
    filter(ONTOLOGY == "CC") %>%
    arrange(p.adjust) %>%
    slice_head(n = 5)
  mf_df <- enrichment_results %>%
    filter(ONTOLOGY == "MF") %>%
    arrange(p.adjust) %>%
    slice_head(n = 5)

  enrich_df <- bind_rows(bp_df, cc_df, mf_df) %>%
    mutate(
      ONTOLOGY = factor(ONTOLOGY, levels = c("BP", "CC", "MF")),
      Description = fct_reorder(Description, -p.adjust)
    )

  if (nrow(enrich_df) == 0) {
    message("筛选后无结果。")
    return(NULL)
  }

  # 5) 绘图（保持你的原样式）
  plot_obj <- ggplot(
    enrich_df,
    aes(x = -log10(pvalue), y = Description, fill = ONTOLOGY)
  ) +
    geom_bar(stat = "identity") +
    facet_grid(ONTOLOGY ~ ., scales = "free_y", space = "free_y") +
    theme(
      legend.title = element_blank(),
      plot.title = element_text(hjust = 0.5),
      axis.title = element_text(size = 15, colour = "black"),
      axis.text.x = element_text(size = 13, colour = "black", angle = 80, hjust = 1),
      axis.text.y = element_text(size = 15, colour = "black"),
      legend.text = element_text(size = 13, colour = "black"),
      panel.background = element_rect(fill = "white"),
      axis.line = element_line(colour = "black", size = 0.5),
      plot.margin = unit(c(0, 1, 1, 2), "cm"),
      strip.background = element_blank(),
      strip.text = element_text(size = 12, face = "bold")
    ) +
    labs(
      title = paste("GO Enrichment (BP top", top_n_bp, ", CC/MF top 5) for", output_prefix),
      x = "-log10(pvalue)",
      y = "Description"
    ) +
    scale_fill_manual(values = ontology_colors) +
    guides(fill = FALSE)

  # 6) 保存（PDF + PNG）
  pdf_filename <- file.path(plot_dir, sprintf("%s_GO_BP_top%d_CC_MF_top5.pdf", output_prefix, top_n_bp))
  png_filename <- file.path(plot_dir, sprintf("%s_GO_BP_top%d_CC_MF_top5.png", output_prefix, top_n_bp))
  csv_filename <- file.path(table_dir, sprintf("%s_GO_BP_top%d_CC_MF_top5.csv", output_prefix, top_n_bp))

  ggsave(filename = pdf_filename, plot = plot_obj, width = plot_width, height = plot_height, device = cairo_pdf)
  ggsave(filename = png_filename, plot = plot_obj, width = plot_width, height = plot_height, dpi = dpi)
  write.csv(enrichment_results, csv_filename, row.names = FALSE)

  message("完成：", pdf_filename, " | ", png_filename, " | ", csv_filename)
  invisible(list(plot = plot_obj, data = enrich_df))
}



# 直接用基因向量 + KEGG GMT 做富集；不做ID转换
enrich_kegg_terms <- function(
    gene_symbols, # 直接用于 enricher 的基因向量（需与 GMT 中的基因ID类型一致）
    gmt_file, # 例如 '/home/data/sjchen/gmt/human/c2.cp.kegg.v2024.1.Hs.symbols.gmt'
    output_prefix,
    plot_dir = "plots",
    table_dir = "tables",
    top_n = 10,
    pvalue_cutoff = 0.05,
    qvalue_cutoff = 0.2,
    remove_prefix = TRUE, # 去掉 KEGG_/HSA_ 等前缀
    wrap_width = 50, # 文本换行宽度
    plot_width = 12,
    plot_height = 8,
    dpi = 300) {
  suppressPackageStartupMessages({
    library(clusterProfiler)
    library(dplyr)
    library(stringr)
    library(forcats)
    library(ggplot2)
  })
  dir.create(plot_dir, showWarnings = FALSE, recursive = TRUE)
  dir.create(table_dir, showWarnings = FALSE, recursive = TRUE)

  # 1) 读取 KEGG GMT
  term2gene <- read.gmt(gmt_file)

  # 2) 富集（不做ID转换）
  enrichment_fit <- tryCatch(
    {
      enricher(
        gene = unique(gene_symbols),
        TERM2GENE = term2gene,
        pvalueCutoff = pvalue_cutoff,
        qvalueCutoff = qvalue_cutoff
      )
    },
    error = function(e) {
      message("KEGG 富集失败: ", e$message)
      return(NULL)
    }
  )
  if (is.null(enrichment_fit) || nrow(enrichment_fit@result) == 0) {
    message("KEGG 富集结果为空。")
    return(NULL)
  }

  # 3) 结果清洗 & 取 top_n
  enrichment_df <- enrichment_fit@result %>%
    arrange(p.adjust) %>%
    mutate(
      Description = Description %>%
        {
          if (remove_prefix) str_replace(., regex("^(KEGG|HSA)[ _:-]*", ignore_case = TRUE), "") else .
        } %>%
        str_replace_all("_+", " ") %>%
        str_replace_all("\\s*\\(hsa\\)\\s*$", "") %>% # 去掉末尾的 (hsa)
        str_squish() %>%
        str_to_sentence() %>%
        stringr::str_wrap(width = wrap_width)
    ) %>%
    slice_head(n = top_n) %>%
    mutate(Description = fct_reorder(Description, -p.adjust))

  if (nrow(enrichment_df) == 0) {
    message("筛选后无 KEGG 条目。")
    return(NULL)
  }

  # 4) 作图（横向条形，最小改动）
  plot_obj <- ggplot(enrichment_df, aes(x = -log10(pvalue), y = Description)) +
    geom_col(fill = "#c3cb8d") +
    labs(
      title = paste0("KEGG Enrichment (top ", top_n, ") - ", output_prefix),
      x = "-log10(pvalue)",
      y = "Pathway"
    ) +
    theme(
      legend.position = "none",
      plot.title = element_text(hjust = 0.5),
      axis.title = element_text(size = 15, colour = "black"),
      axis.text.x = element_text(size = 13, colour = "black", angle = 80, hjust = 1),
      axis.text.y = element_text(size = 15, colour = "black"),
      panel.background = element_rect(fill = "white"),
      axis.line = element_line(colour = "black", size = 0.5),
      plot.margin = unit(c(0, 1, 1, 2), "cm")
    )

  # 5) 保存（PDF + PNG + CSV）
  pdf_file <- file.path(plot_dir, sprintf("%s_KEGG_top%d.pdf", output_prefix, top_n))
  png_file <- file.path(plot_dir, sprintf("%s_KEGG_top%d.png", output_prefix, top_n))
  csv_file <- file.path(table_dir, sprintf("%s_KEGG_top%d.csv", output_prefix, top_n))

  ggsave(filename = pdf_file, plot = plot_obj, width = plot_width, height = plot_height, device = cairo_pdf)
  ggsave(filename = png_file, plot = plot_obj, width = plot_width, height = plot_height, dpi = dpi)
  write.csv(enrichment_fit@result, csv_file, row.names = FALSE)

  message("完成：", pdf_file, " | ", png_file, " | ", csv_file)
  invisible(list(plot = plot_obj, data = enrichment_df, enrich = enrichment_fit))
}

#' @title 基因GO/KEGG富集分析及可视化函数
#'
#' @description
#' 该函数基于输入的目标基因向量和GMT注释文件，完成GO或KEGG富集分析，
#' 筛选显著富集条目并生成统计表格，同时绘制可视化图片，支持自定义输出路径和展示参数。
#'
#' @param gene_symbols 字符向量/基因名称向量。用于进行富集分析的目标基因集合，基因名称需与GMT文件中的基因注释格式一致。
#' @param gmt_file 字符型。GO/KEGG注释信息的GMT格式文件路径，支持绝对路径或相对路径。
#' @param output_prefix 字符型。生成的富集分析表格和可视化图片的统一文件前缀，用于区分不同分析结果。
#' @param mode 字符型。富集分析类型，可选"GO"（默认）或"KEGG"，分别对应基因本体论分析和代谢通路分析。
#' @param go_category 字符型。仅当mode="GO"时有效，可选"BP"（默认，生物过程）、"CC"（细胞组分）、"MF"（分子功能），指定GO分析的具体分类。
#' @param metric 字符型。可视化图片采用的统计指标，默认"p.adjust"，还可选择"pvalue"（原始P值）。
#' @param plot_dir 字符型。富集分析可视化图片的输出目录，默认"plots"，若目录不存在将自动创建。
#' @param table_dir 字符型。富集分析统计结果表格的输出目录，默认"tables"，若目录不存在将自动创建。
#' @param top_n 整数型。可视化图片中展示的顶部显著富集条目数量，默认5，即展示富集显著性最强的前5个条目。
#' @param pvalue_cutoff 数值型。富集分析原始P值筛选阈值，默认0.05，低于该值的条目被认为具有初步统计学显著性。
#' @param qvalue_cutoff 数值型。富集分析校正P值（Q值）筛选阈值，默认0.2，低于该值的条目被认为具有较低假发现率，可靠性更高。
#' @param plot_width 数值型。可视化图片的宽度（单位：英寸），默认8，可根据展示需求调整。
#' @param plot_height 数值型。可视化图片的高度（单位：英寸），默认6，可根据展示需求调整。
#' @param dpi 数值型。可视化图片的分辨率（单位：dpi），默认300，为学术论文常用高清分辨率标准。
#'
#'
enrich_terms <- function(
    gene_symbols, # 基因向量
    gmt_file, # GMT 文件路径
    output_prefix, # 输出文件前缀
    mode = "GO", # 模式: "GO" 或 "KEGG"
    go_category = "BP", # 仅在 mode="GO" 时有效: "BP", "CC", "MF"
    metric = "p.adjust", # 用于画图的指标，默认 p.adjust
    plot_dir = "enrichment_plots",
    table_dir = "enrichment_tables",
    top_n = 5, # 默认只展示 Top 5
    pvalue_cutoff = 0.05,
    qvalue_cutoff = 0.2,
    plot_width = 8,
    plot_height = 6,
    dpi = 300) {
  suppressPackageStartupMessages({
    library(clusterProfiler)
    library(dplyr)
    library(stringr)
    library(ggplot2)
    library(forcats)
  })

  # 创建目录
  dir.create(plot_dir, showWarnings = FALSE, recursive = TRUE)
  dir.create(table_dir, showWarnings = FALSE, recursive = TRUE)

  # ============================================================================
  # 1. 读 GMT 并进行富集 (逻辑保持不变)
  # ============================================================================
  term2gene <- read.gmt(gmt_file)

  enrich_res <- tryCatch(
    {
      enricher(
        gene = unique(gene_symbols),
        TERM2GENE = term2gene,
        pvalueCutoff = pvalue_cutoff,
        qvalueCutoff = qvalue_cutoff
      )
    },
    error = function(e) {
      message("富集分析失败: ", e$message)
      return(NULL)
    }
  )

  if (is.null(enrich_res) || nrow(enrich_res@result) == 0) {
    message("富集结果为空。")
    return(NULL)
  }

  res_df <- enrich_res@result

  # ============================================================================
  # 2. 数据清洗 (根据模式分流，仅清洗ID和Ontology，Description留给后面绘图部分处理)
  # ============================================================================

  plot_input_df <- NULL

  if (mode == "GO") {
    # --- GO 模式 ---
    # 解析 ONTOLOGY (假设ID格式为 GOBP_xxx)
    res_df <- res_df %>%
      mutate(
        ONTOLOGY = sub("^GO", "", sub("_.*", "", ID)),
        # 这里只做基础清洗，去除 GOBP_ 等前缀，下划线换空格
        # 大小写和换行完全交给绘图模块
        Description = sub("^GO[A-Z]+_", "", Description) %>% str_replace_all("_", " ")
      ) %>%
      filter(ONTOLOGY %in% go_category)%>%
      filter(p.adjust < pvalue_cutoff)%>%
      filter(qvalue < qvalue_cutoff)%>%
      arrange(p.adjust)

    # 筛选类别
    if (go_category %in% c("BP", "CC", "MF")) {
      plot_input_df <- res_df %>% filter(ONTOLOGY == go_category)
      cat(sprintf("GO模式: 仅保留 %s 类别。\n", go_category))
    } else {
      plot_input_df <- res_df
    }
  } else if (mode == "KEGG") {
    # --- KEGG 模式 ---
    plot_input_df <- res_df %>%
      mutate(
        # 清洗 KEGG 前缀和后缀
        Description = Description %>%
          str_replace(regex("^(KEGG|HSA)[ _:-]*", ignore_case = TRUE), "") %>%
          str_replace_all("_+", " ") %>%
          str_replace_all("\\s*\\(hsa\\)\\s*$", "") %>%
          str_squish()
      )%>%
      filter(p.adjust < pvalue_cutoff)%>%
      filter(qvalue < qvalue_cutoff)%>%
      arrange(p.adjust)
  } else {
    stop("mode 参数必须是 'GO' 或 'KEGG'")
  }

  if (is.null(plot_input_df) || nrow(plot_input_df) == 0) {
    message("筛选后无结果，无法绘图。")
    return(NULL)
  }

  # ============================================================================
  # 3. 严格复刻 SCP_Barplot_Simple 的绘图逻辑
  # ============================================================================

  # --- 3.1 数据清洗部分 (完全照搬) ---
  plot_input_df <- plot_input_df %>%
    mutate(
      metric_val = -log10(.data[[metric]]),
      # 字母大写 + 自动换行 (源码精髓)
      Description = stringr::str_to_sentence(Description),
      Description = stringr::str_wrap(Description, width = 30)
    ) %>%
    arrange(desc(metric_val))


  plot_df <- plot_input_df %>% head(top_n)

  # 锁定排序 (画图时让最长的柱子在最上面)
  plot_df$Description <- factor(plot_df$Description,
    levels = rev(plot_df$Description)
  )

  # 计算 X 轴扩充上限 (源码逻辑：1.3倍)
  y_limit <- 1.3 * max(plot_df$metric_val, na.rm = TRUE)

  # --- 3.2 绘图部分 (完全照搬) ---
  plot_obj <- ggplot(plot_df, aes(
    x = Description,
    y = metric_val,
    fill = metric_val # 这里的 fill 虽然映射了但下面 geom_bar 覆盖了颜色
  )) +
    # 【源码特征 1】：宽度0.9 + 黑色边框 + 固定颜色
    # 注意：您原来的代码里这里写死为 fill = '#3288BD'，这会覆盖 aes 中的 fill
    # 如果您想区分 GO/KEGG 颜色，可以在这里用 if 判断
    geom_bar(
      width = 0.9, stat = "identity", color = "black",
      fill = if (mode == "GO") "#3288BD" else "#BC3C29"
    ) +

    # 【源码特征 3】：坐标轴暴力留白
    scale_y_continuous(
      limits = c(0, y_limit),
      expand = expansion(mult = c(0, 0))
    ) +
    labs(x = NULL, y = paste0("-log10(", metric, ")")) +
    coord_flip() +

    # 【源码特征 4】：主题细节 (完全一致)
    theme_bw(base_size = 15) +
    theme(
      # 虚线网格
      panel.grid.major = element_line(colour = "grey80", linetype = 2),
      aspect.ratio = 1, # 这个在长条目时可能会导致图压得很扁，若有问题可注释掉
      panel.grid.major.y = element_blank(),
      axis.text = element_text(color = "black", size = 15),
      axis.line = element_line(color = "black", linewidth = 0.6),
      legend.position = "right" # 虽然这里没有用到 legend (因为 fill 被固定色覆盖了)
    )

  # ============================================================================
  # 4. 保存
  # ============================================================================

  tag <- ifelse(mode == "GO", paste0("GO_", go_category), "KEGG")

  pdf_file <- file.path(plot_dir, sprintf("%s_%s_top%d.pdf", output_prefix, tag, top_n))
  png_file <- file.path(plot_dir, sprintf("%s_%s_top%d.png", output_prefix, tag, top_n))
  csv_file <- file.path(table_dir, sprintf("%s_%s_full.csv", output_prefix, tag))

  ggsave(filename = pdf_file, plot = plot_obj, width = plot_width, height = plot_height, device = cairo_pdf)
  ggsave(filename = png_file, plot = plot_obj, width = plot_width, height = plot_height, dpi = dpi)
  write.csv(plot_input_df, csv_file, row.names = FALSE)

  message("完成: ", pdf_file)
  return(plot_obj)
}

# ==============================================================================
# Seurat Workflow
# ==============================================================================

#' @title 基本的Seurat 流程，包含去除污染和双细胞
#'
#' @description
#' 这是一个经过优化的函数，将列表中的多个 Seurat 对象进行质量控制
#'
#' @param scedata Seurat对象 (v3, v4,或 v5)。
#' @param method 数据的标准化处理方法，可选 "SCT" 或 "standard"。
#'
#' @param species 物种来源
#' @param decontX_threshold (数值) decontX 污染阈值，默认 0.3。
#' @param cell_cycle_genes 细胞周期基因列表，默认为 cc.genes.updated.2019。
#' @param ncount_rna_min 最小 nCount_RNA 阈值，默认 150。
#' @param ncount_rna_max 最大 nCount_RNA 阈值，默认 99999。
#' @param nfeature_rna_min 最小 nFeature_RNA 阈值，默认 150。
#' @param nfeature_rna_max 最大 nFeature_RNA 阈值，默认 99999。
#' @param percent_mt_max 最大线粒体基因百分比阈值，默认 5。
#' @param resolution_range 聚类分辨率范围，默认 seq(0.4)。
#' @param harmony_options Harmony 整合的参数列表，默认值：list(tau = 0.5, max_iter = 50, early_stop = TRUE, epsilon_kl = 1e-5, theta = 4)
#'
run_seurat_workflow <- function(seurat_obj,
                            method = c("SCT", "standard"),
                            species = c("mouse", "human"),
                            decontX_threshold = 0.3,
                            cell_cycle_genes = cc.genes.updated.2019,
                            ncount_rna_min = 150, ncount_rna_max = 99999,
                            nfeature_rna_min = 150, nfeature_rna_max = 99999,
                            percent_mt_max = 5,
                            resolution_range = seq(0.4),
                            harmony_options = list(tau = 0.5, max_iter = 50, early_stop = TRUE, epsilon_kl = 1e-5, theta = 4),
                            ...) {
  legacy_args <- map_legacy_args(
    list(...),
    c(
      nCount_RNA_min = "ncount_rna_min",
      nCount_RNA_max = "ncount_rna_max",
      nFeature_RNA_min = "nfeature_rna_min",
      nFeature_RNA_max = "nfeature_rna_max"
    ),
    "run_seurat_workflow"
  )
  if (missing(ncount_rna_min) && !is.null(legacy_args$ncount_rna_min)) ncount_rna_min <- legacy_args$ncount_rna_min
  if (missing(ncount_rna_max) && !is.null(legacy_args$ncount_rna_max)) ncount_rna_max <- legacy_args$ncount_rna_max
  if (missing(nfeature_rna_min) && !is.null(legacy_args$nfeature_rna_min)) nfeature_rna_min <- legacy_args$nfeature_rna_min
  if (missing(nfeature_rna_max) && !is.null(legacy_args$nfeature_rna_max)) nfeature_rna_max <- legacy_args$nfeature_rna_max

  method <- match.arg(method)
  species <- match.arg(species)

  # ====== Quality Control ======
  if (species == "mouse") {
    seurat_obj[["percent.mt"]] <- PercentageFeatureSet(seurat_obj, pattern = "^mt-")
    seurat_obj[["percent.ribo"]] <- PercentageFeatureSet(seurat_obj, pattern = "^Rpl|^Rps")
    seurat_obj[["percent.hb"]] <- PercentageFeatureSet(seurat_obj, pattern = "^Hba|^Hbb")
  } else {
    seurat_obj[["percent.mt"]] <- PercentageFeatureSet(seurat_obj, pattern = "^MT-")
    seurat_obj[["percent.ribo"]] <- PercentageFeatureSet(seurat_obj, pattern = "^RPL|^RPS")
    seurat_obj[["percent.hb"]] <- PercentageFeatureSet(seurat_obj, pattern = "^HBA|^HBB")
  }

  seurat_obj <- subset(seurat_obj, subset = nCount_RNA > ncount_rna_min &
    nCount_RNA < ncount_rna_max &
    nFeature_RNA > nfeature_rna_min &
    nFeature_RNA < nfeature_rna_max &
    percent.mt < percent_mt_max)

  # ====== Decontamination ======
  seurat_obj_list <- SplitObject(seurat_obj, split.by = "sample")
  seurat_obj_list <- lapply(seurat_obj_list, function(sample_obj) {
    decontx_results <- decontX::decontX(sample_obj@assays$RNA$counts)
    sample_obj$Contamination <- decontx_results$contamination
    sample_obj <- sample_obj[, sample_obj$Contamination < decontX_threshold]
    return(sample_obj)
  })

  # ====== Doublet Removal ======
  # scedata2 <- lapply(obj.list, function(obj) {
  #   sce <- as.SingleCellExperiment(obj)
  #   sce <- scDblFinder::scDblFinder(sce)
  #   singlets <- which(sce$scDblFinder.class == "singlet")
  #   obj <- obj[, colnames(obj)[singlets]]
  # })

  # ====== Doublet Removal (Stricter Version) ======
  # 我们将预期的双细胞率 (dbr) 显式设定为 0.1 (10%)。
  # 对于大多数 10x 数据，默认估算值通常低于 10%，手动设定为 0.1 会使过滤标准变得更严格。
  # 如果你觉得还不够严格，可以尝试提高到 0.12 或 0.15，但要小心误杀稀有细胞群。

  filtered_obj_list <- lapply(seurat_obj_list, function(sample_obj) {
    # 1. 将 Seurat 对象转换为 SingleCellExperiment 对象
    sce_obj <- as.SingleCellExperiment(sample_obj)

    # 2. 运行 scDblFinder，加入 dbr 参数以提高严格度
    # 注意：这里 dbr = 0.1 是关键修改点
    sce_obj <- scDblFinder::scDblFinder(sce_obj, dbr = 0.15)

    # 3. 提取被判定为单细胞 (singlet) 的细胞索引
    # 此时的分类是基于更严格的 dbr 标准得出的
    singlet_indices <- which(sce_obj$scDblFinder.class == "singlet")

    # 4. 根据索引取子集，只保留单细胞
    sample_obj <- sample_obj[, colnames(sample_obj)[singlet_indices]]

    # 返回过滤后的 Seurat 对象
    return(sample_obj)
  })

  # ====== Merge Data ======
  processed_seurat_obj <- merge(filtered_obj_list[[1]], filtered_obj_list[2:length(filtered_obj_list)])
  processed_seurat_obj <- NormalizeData(processed_seurat_obj) %>%
    FindVariableFeatures() %>%
    ScaleData()

  # ====== Cell Cycle Scoring ======
  if (species == "mouse") {
    s_phase_genes <- homologene::homologene(cell_cycle_genes$s.genes, inTax = 9606, outTax = 10090)$`10090`
    g2m_phase_genes <- homologene::homologene(cell_cycle_genes$g2m.genes, inTax = 9606, outTax = 10090)$`10090`
  } else {
    s_phase_genes <- cell_cycle_genes$s.genes
    g2m_phase_genes <- cell_cycle_genes$g2m.genes
  }

  s_phase_genes <- s_phase_genes[s_phase_genes %in% rownames(processed_seurat_obj)]
  g2m_phase_genes <- g2m_phase_genes[g2m_phase_genes %in% rownames(processed_seurat_obj)]

  processed_seurat_obj <- JoinLayers(processed_seurat_obj)
  processed_seurat_obj <- CellCycleScoring(processed_seurat_obj, s.features = s_phase_genes, g2m.features = g2m_phase_genes, set.ident = TRUE)
  processed_seurat_obj[["RNA"]] <- split(processed_seurat_obj[["RNA"]], f = processed_seurat_obj$sample)

  # ====== Normalization & Scaling ======
  if (method == "standard") {
    processed_seurat_obj <- NormalizeData(processed_seurat_obj)
    processed_seurat_obj <- FindVariableFeatures(processed_seurat_obj, selection.method = "vst", nfeatures = 2000)
    variable_genes <- VariableFeatures(processed_seurat_obj)

    ribosomal_genes <- grep("^Rpl|^Rps", variable_genes, value = TRUE)
    mitochondrial_genes <- grep("^mt-", variable_genes, value = TRUE)
    erythroid_genes <- grep("^Hba|^Hbb", variable_genes, value = TRUE)

    vars_to_regress <- c("S.Score", "G2M.Score")
    if (length(ribosomal_genes) > 3) vars_to_regress <- c(vars_to_regress, "percent.ribo")
    if (length(mitochondrial_genes) > 3) vars_to_regress <- c(vars_to_regress, "percent.mt")
    if (length(erythroid_genes) >= 3) vars_to_regress <- c(vars_to_regress, "percent.hb")

    processed_seurat_obj <- ScaleData(processed_seurat_obj, vars.to.regress = vars_to_regress)
  } else if (method == "SCT") {
    processed_seurat_obj <- FindVariableFeatures(processed_seurat_obj, selection.method = "vst", nfeatures = 3000)
    variable_genes <- VariableFeatures(processed_seurat_obj)

    sct_vars <- c("S.Score", "G2M.Score")
    if (sum(grepl("^Rpl|^Rps", variable_genes)) > 3) sct_vars <- c(sct_vars, "percent.ribo")
    if (sum(grepl("^mt-", variable_genes)) > 3) sct_vars <- c(sct_vars, "percent.mt")
    if (sum(grepl("^Hba|^Hbb", variable_genes)) > 3) sct_vars <- c(sct_vars, "percent.hb")

    processed_seurat_obj <- SCTransform(processed_seurat_obj,
      vst.flavor = "v2",
      method = "glmGamPoi",
      vars.to.regress = sct_vars,
      return.only.var.genes = FALSE
    )
  }

  # ====== Dimensional Reduction & Integration ======
  processed_seurat_obj <- RunPCA(processed_seurat_obj)
  processed_seurat_obj <- IntegrateLayers(
    object = processed_seurat_obj,
    method = HarmonyIntegration,
    orig.reduction = "pca",
    new.reduction = "harmony",
    verbose = FALSE,
    .options = harmony_options
  )

  processed_seurat_obj <- FindNeighbors(processed_seurat_obj, reduction = "harmony", dims = 1:20)
  processed_seurat_obj <- FindClusters(processed_seurat_obj, resolution = resolution_range)
  processed_seurat_obj <- RunUMAP(processed_seurat_obj, reduction = "harmony", dims = 1:20, reduction.name = "umap.harmony")

  return(processed_seurat_obj)
}

#' @title 从Seurat对象中提取指定细胞并重新聚类 (含 Harmony 去批次功能)
#'
#' @description
#' 这是一个经过优化的函数，用于从一个大的 Seurat 对象中提取一个或多个
#' 细胞类型，并对这个子集重新执行标准化的降维聚类流程。
#' 如果存在批次效应，可以选择整合 Harmony 算法进行校正。
#'
#' @param seurat_obj Seurat对象 (v3, v4,或 v5)。
#' @param cell_names (字符向量) 要提取的细胞名称。
#'   例如: c("CD4+ T cells", "CD8+ T cells")。
#' @param cell_type_col (字符串) 在 seurat_obj@meta.data 中包含细胞类型注释的列名。
#'   默认为 "cell.type"。
#' @param use_sctransform (逻辑值) 是否使用 SCTransform 工作流？
#'   TRUE: 运行 SCTransform()。FALSE: 运行标准 LogNormalize 流程。
#' @param assay (字符串) 如果 use_sctransform = FALSE, 指定用于标准工作流的 assay。
#'   默认为 "RNA"。
#' @param use_harmony (逻辑值) **[新增]** 是否运行 Harmony 去除批次效应？
#'   默认为 FALSE。
#' @param batch_col (字符串) **[新增]** 如果 use_harmony = TRUE，指定 meta.data 中
#'   代表批次/样本来源的列名 (例如 "orig.ident" 或 "sample")。默认为 "orig.ident"。
#' @param n_pcs (数值) PCA 使用的 PC 数量。默认为 20。
#' @param dims (数值向量) 用于 FindNeighbors, RunUMAP (及 RunHarmony) 的维度数。
#'   默认为 1:20。
#' @param resolution (数值) FindClusters 的聚类分辨率。默认为 0.2。
#' @param verbose (逻辑值) 是否打印 Seurat 函数运行时的消息。默认为 FALSE。
#'
#' @return 重新聚类后的 Seurat 子集对象。
#'
recluster_seurat_subset <- function(seurat_obj,
                               cell_names,
                               cell_type_col = "cell.type",
                               use_sctransform = FALSE,
                               assay = "RNA",
                               use_harmony = FALSE, # 新增参数
                               batch_col = "orig.ident", # 新增参数
                               n_pcs = 20,
                               dims = 1:20,
                               resolution = 0.2,
                               verbose = FALSE,
                               ...) {
  legacy_args <- map_legacy_args(
    list(...),
    c(npcs = "n_pcs"),
    "recluster_seurat_subset"
  )
  if (missing(n_pcs) && !is.null(legacy_args$n_pcs)) n_pcs <- legacy_args$n_pcs

  # --- 0. 沉默化加载依赖包 ---
  suppressPackageStartupMessages(library(Seurat))
  suppressPackageStartupMessages(library(dplyr))
  suppressPackageStartupMessages(library(rlang))
  if (use_harmony) {
    if (!requireNamespace("harmony", quietly = TRUE)) {
      stop("错误: 检测到 use_harmony = TRUE，但未安装 'harmony' 包。\n请运行 install.packages('harmony') 或 devtools::install_github('immunogenomics/harmony')")
    }
    suppressPackageStartupMessages(library(harmony))
  }

  # --- 1. 验证输入 ---

  # 检查细胞类型列
  if (!cell_type_col %in% colnames(seurat_obj@meta.data)) {
    stop(paste0("错误: '", cell_type_col, "' 不是 meta.data 中的有效列名。"))
  }

  # 检查 Harmony 批次列
  if (use_harmony && !batch_col %in% colnames(seurat_obj@meta.data)) {
    stop(paste0("错误: 您启用了 Harmony，但在 meta.data 中找不到批次列 '", batch_col, "'。"))
  }

  # 检查细胞是否存在
  available_cells <- unique(as.character(seurat_obj@meta.data[[cell_type_col]]))
  cells_found <- cell_names[cell_names %in% available_cells]

  if (length(cells_found) == 0) {
    stop(paste0("错误: 在 '", cell_type_col, "' 列中找不到您提供的任何细胞名称。"))
  }

  cells_not_found <- cell_names[!cell_names %in% available_cells]
  if (length(cells_not_found) > 0) {
    warning(paste0("警告: 找不到以下细胞名称: ", paste(cells_not_found, collapse = ", ")))
  }

  if (max(dims) > n_pcs) {
    warning(paste0("`dims` 最大值大于 `n_pcs`。将自动使用 1:", n_pcs))
    dims <- 1:n_pcs
  }

  # --- 2. 提取子集 ---

  if (verbose) {
    message(paste0("正在提取 ", length(cells_found), " 种细胞..."))
  }

  col_sym <- rlang::sym(cell_type_col)
  seurat_subset <- subset(seurat_obj, subset = !!col_sym %in% cells_found)

  # --- 3. 标准化与预处理 ---

  if (use_sctransform) {
    if (verbose) message("正在运行 SCTransform...")
    seurat_subset <- Seurat::SCTransform(seurat_subset, verbose = verbose)
    downstream_assay <- "SCT"
  } else {
    if (verbose) message(paste0("正在运行 ", assay, " 标准工作流..."))
    Seurat::DefaultAssay(seurat_subset) <- assay
    seurat_subset <- Seurat::NormalizeData(seurat_subset, verbose = verbose)
    seurat_subset <- Seurat::FindVariableFeatures(seurat_subset, verbose = verbose)
    seurat_subset <- Seurat::ScaleData(seurat_subset,
      features = Seurat::VariableFeatures(seurat_subset),
      verbose = verbose
    )
    downstream_assay <- assay
  }

  # --- 4. PCA (必须步骤) ---
  if (verbose) message("正在运行 PCA...")
  seurat_subset <- Seurat::RunPCA(seurat_subset,
    assay = downstream_assay,
    npcs = n_pcs,
    verbose = verbose
  )

  # --- 5. Harmony 去批次 (可选步骤) ---

  # 定义后续步骤使用的 reduction 名称
  reduction_to_use <- "pca"

  if (use_harmony) {
    if (verbose) message(paste0("正在基于 '", batch_col, "' 运行 Harmony 去批次..."))

    seurat_subset <- harmony::RunHarmony(
      object = seurat_subset,
      group.by.vars = batch_col,
      assay.use = downstream_assay,
      reduction.save = "harmony",
      verbose = verbose
    )

    # 切换后续使用的 reduction 为 harmony
    reduction_to_use <- "harmony"
  }

  # --- 6. 邻居查找与聚类 ---

  if (verbose) message(paste0("正在基于 '", reduction_to_use, "' 进行聚类和 UMAP..."))

  seurat_subset <- Seurat::FindNeighbors(seurat_subset,
    reduction = reduction_to_use, # 动态切换 pca 或 harmony
    dims = dims,
    verbose = verbose
  )

  seurat_subset <- Seurat::FindClusters(seurat_subset,
    resolution = resolution,
    verbose = FALSE
  )

  seurat_subset <- Seurat::RunUMAP(seurat_subset,
    reduction = reduction_to_use, # 动态切换 pca 或 harmony
    dims = dims,
    verbose = verbose
  )

  if (verbose) {
    message(paste0(
      "完成。基于 ", reduction_to_use,
      " 找到 ", length(unique(seurat_subset$seurat_clusters)), " 个新簇。"
    ))
  }

  return(seurat_subset)
}






#' @description
#' SCP 的核心 ggplot2 主题 (基于 theme_minimal)
#'
#' @param base_size 基础字体大小 (默认 12)
#' @param base_family 基础字体 (默认 "sans")
#'
theme_sc_minimal <- function(base_size = 12, base_family = "sans") {
  # 从 theme_minimal() 开始
  base_theme <- ggplot2::theme_minimal(base_size = base_size, base_family = base_family)

  # 修改 base_theme
  base_theme +
    ggplot2::theme(
      # 移除主要和次要网格线
      panel.grid.major = ggplot2::element_blank(),
      panel.grid.minor = ggplot2::element_blank(),

      # (可选) 它还定义了边框，这更像 theme_bw()
      panel.border = ggplot2::element_rect(colour = "black", fill = NA, size = 1),

      # 优化坐标轴文本
      axis.text = ggplot2::element_text(color = "black", size = base_size),
      axis.ticks = ggplot2::element_line(color = "black", size = 0.5),

      # 优化分面标签 (如果你用 facet_wrap)
      strip.text = ggplot2::element_text(
        face = "bold",
        size = base_size,
        margin = ggplot2::margin(b = 5, t = 5) # 增加标签和图的间距
      ),
      strip.background = ggplot2::element_blank() # 移除分面背景
    )
}


plot_dotplot <- function(object,
                         markers,
                         group_by = NULL,
                         # --- 是否标准化 ---
                         standardize = TRUE, # TRUE: 使用 avg.exp.scaled; FALSE: 使用 avg.exp
                         # --- 颜色范围 ---
                         color_limits = NULL, # NULL 表示自动使用数据真实范围
                         symmetric_limits = FALSE, # TRUE 时按 0 对称，适合 Z-score
                         # --- 配色参数 ---
                         col_palette = "RdBu", # "Viridis", "Magma", "RdYlBu", "Spectral" 等
                         # --- 描边参数 ---
                         stroke_size = 0.8,
                         stroke_color = "black",
                         # --- 布局参数 ---
                         rot_x = 45,
                         swap_axes = FALSE,
                         base_size = 12,
                         font_family = "sans",
                         outfile = NULL,
                         ...) {
  legacy_args <- map_legacy_args(
    list(...),
    c("group.by" = "group_by"),
    "plot_dotplot"
  )

  if (missing(group_by) && !is.null(legacy_args$group_by)) {
    group_by <- legacy_args$group_by
  }

  suppressPackageStartupMessages({
    library(Seurat)
    library(ggplot2)
    library(dplyr)
    library(scales)
    library(viridis)
  })

  # 1. 数据准备 -------------------------------------------------------------

  if (!is.null(group_by)) {
    if (!group_by %in% colnames(object@meta.data)) {
      stop("group_by not found in object@meta.data: ", group_by)
    }
    Idents(object) <- group_by
  }

  # 保留 markers 原始顺序
  valid_genes <- markers[markers %in% rownames(object)]

  if (length(valid_genes) == 0) {
    stop("No markers found in object.")
  }

  # scale = TRUE 时 Seurat 会计算 avg.exp.scaled
  # scale = FALSE 时保留 avg.exp 原始平均表达
  dotplot_obj <- DotPlot(
    object = object,
    features = valid_genes,
    scale = standardize
  )

  plot_df <- dotplot_obj$data

  # 固定显示顺序
  plot_df$features.plot <- factor(
    plot_df$features.plot,
    levels = rev(valid_genes)
  )

  plot_df$id <- factor(
    plot_df$id,
    levels = levels(Idents(object))
  )

  # 2. 决定颜色使用哪一列 ----------------------------------------------------

  if (standardize) {
    if ("avg.exp.scaled" %in% colnames(plot_df)) {
      color_col <- "avg.exp.scaled"
      color_label <- "Mean Exp\nZ-score"
    } else {
      warning("avg.exp.scaled not found. Falling back to avg.exp.")
      color_col <- "avg.exp"
      color_label <- "Mean Exp"
    }
  } else {
    color_col <- "avg.exp"
    color_label <- "Mean Exp"
  }

  color_values <- plot_df[[color_col]]
  color_values <- color_values[is.finite(color_values)]

  if (length(color_values) == 0) {
    stop("No finite values found in color column: ", color_col)
  }

  # 3. 颜色范围：默认按照数据原本范围 ---------------------------------------

  if (is.null(color_limits)) {
    if (symmetric_limits) {
      max_abs <- max(abs(color_values), na.rm = TRUE)
      limits <- c(-max_abs, max_abs)
    } else {
      limits <- range(color_values, na.rm = TRUE)
    }
  } else {
    limits <- color_limits
  }

  # 避免所有值一样时 scale 报错
  if (diff(limits) == 0) {
    pad <- ifelse(limits[1] == 0, 0.01, abs(limits[1]) * 0.01)
    limits <- c(limits[1] - pad, limits[2] + pad)
  }

  # 4. 核心绘图 -------------------------------------------------------------

  plot_obj <- ggplot(plot_df, aes(x = id, y = features.plot)) +
    geom_point(
      aes(
        fill = .data[[color_col]],
        size = pct.exp
      ),
      shape = 21,
      color = stroke_color,
      stroke = stroke_size
    ) +
    labs(x = NULL, y = NULL) +
    scale_size(
      range = c(0, 8),
      limits = c(0, 100),
      breaks = c(0, 25, 50, 75, 100),
      name = "Percent\nExpressed"
    ) +
    theme_bw(
      base_size = base_size,
      base_family = font_family
    ) +
    theme(
      panel.grid.major = element_line(
        colour = "grey92",
        linewidth = 0.2
      ),
      panel.grid.minor = element_blank(),
      axis.text.x = element_text(
        color = "black",
        angle = rot_x,
        hjust = ifelse(rot_x > 0, 1, 0.5),
        vjust = ifelse(rot_x > 0, 1, 0.5)
      ),
      axis.text.y = element_text(color = "black"),
      legend.title = element_text(
        size = base_size - 2,
        face = "bold"
      ),
      legend.text = element_text(size = base_size - 2)
    ) +
    guides(
      size = guide_legend(
        order = 1,
        override.aes = list(
          shape = 21,
          color = "black",
          stroke = 0.5,
          fill = "grey70"
        )
      ),
      fill = guide_colorbar(
        order = 2,
        ticks.colour = "black",
        frame.colour = "black",
        barwidth = 0.8,
        barheight = 4
      )
    )

  # 5. 配色逻辑 -------------------------------------------------------------

  if (tolower(col_palette) %in% c("viridis", "magma", "plasma", "inferno", "cividis")) {
    plot_obj <- plot_obj +
      scale_fill_viridis_c(
        option = tolower(col_palette),
        name = color_label,
        limits = limits,
        oob = scales::squish
      )
  } else if (col_palette == "RdBu") {
    plot_obj <- plot_obj +
      scale_fill_gradientn(
        colors = c("#313695", "#FFFFFF", "#A50026"),
        name = color_label,
        limits = limits,
        oob = scales::squish
      )
  } else if (col_palette == "RdYlBu") {
    plot_obj <- plot_obj +
      scale_fill_gradientn(
        colors = c("#4575B4", "#FFFFBF", "#D73027"),
        name = color_label,
        limits = limits,
        oob = scales::squish
      )
  } else if (col_palette == "Spectral") {
    plot_obj <- plot_obj +
      scale_fill_gradientn(
        colors = rev(RColorBrewer::brewer.pal(11, "Spectral")),
        name = color_label,
        limits = limits,
        oob = scales::squish
      )
  } else if (length(col_palette) > 1) {
    plot_obj <- plot_obj +
      scale_fill_gradientn(
        colors = col_palette,
        name = color_label,
        limits = limits,
        oob = scales::squish
      )
  } else {
    plot_obj <- plot_obj +
      scale_fill_gradientn(
        colors = c("#2166AC", "#F7F7F7", "#B2182B"),
        name = color_label,
        limits = limits,
        oob = scales::squish
      )
  }

  # 6. 坐标翻转 -------------------------------------------------------------

  if (swap_axes) {
    plot_obj <- plot_obj +
      coord_flip() +
      theme(
        axis.text.x = element_text(
          angle = rot_x,
          hjust = 1,
          vjust = 1
        )
      )
  }

  # 7. 输出 -----------------------------------------------------------------

  if (!is.null(outfile)) {
    n_x <- length(unique(plot_df$id))
    n_y <- length(unique(plot_df$features.plot))

    if (swap_axes) {
      temp <- n_x
      n_x <- n_y
      n_y <- temp
    }

    calc_width <- max(4, 1.5 + n_x * 0.35)
    calc_height <- max(3, 1 + n_y * 0.35)

    ggsave(
      outfile,
      plot = plot_obj,
      width = calc_width,
      height = calc_height,
      limitsize = FALSE,
      bg = "white"
    )
  }

  return(plot_obj)
}
# cell type ratio plot
plot_cell_type_sankey <- function(seurat_obj,
                                  group_col = "orig.ident",
                                  palette = NULL,
                                  order_levels = NULL,
                                  drop_unused = TRUE,
                                  cell_type_col = "cell.type",
                                  output_file = NULL,
                                  width = 10,
                                  height = 5,
                                  dpi = 300,
                                  ...) {
  legacy_args <- map_legacy_args(
    list(...),
    c(
      use_group = "group_col",
      cell_type = "cell_type_col",
      file = "output_file"
    ),
    "plot_cell_type_sankey"
  )
  if (missing(group_col) && !is.null(legacy_args$group_col)) group_col <- legacy_args$group_col
  if (missing(cell_type_col) && !is.null(legacy_args$cell_type_col)) cell_type_col <- legacy_args$cell_type_col
  if (missing(output_file) && !is.null(legacy_args$output_file)) output_file <- legacy_args$output_file
  # ↑ 修改点1: 默认 width=10, height=5，让图看起来更扁、更宽
  suppressPackageStartupMessages({
    library(ggplot2)
    library(dplyr)
    library(ggalluvial)
  })

  # —————————— 【数据清洗与验证】 ——————————
  if (!inherits(seurat_obj, "Seurat")) stop("Input 'seurat_obj' must be a Seurat object.")

  meta_data <- seurat_obj@meta.data

  if (!group_col %in% colnames(meta_data)) stop("Column '", group_col, "' not found.")
  if (!cell_type_col %in% colnames(meta_data)) stop("Column '", cell_type_col, "' not found.")

  meta_data <- meta_data %>% filter(!is.na(.data[[cell_type_col]]))

  if (!is.null(order_levels)) {
    if (length(order_levels) == 2 && is.list(order_levels)) {
      meta_data[[group_col]] <- factor(meta_data[[group_col]], levels = order_levels[[1]])
      meta_data[[cell_type_col]] <- factor(meta_data[[cell_type_col]], levels = order_levels[[2]])
    } else {
      warning("'order_levels' format incorrect. Using default order.")
    }
  }

  # —————————— 【计算频率】 ——————————
  ratio_df <- meta_data %>%
    count(.data[[group_col]], .data[[cell_type_col]], name = "n") %>%
    group_by(.data[[group_col]]) %>%
    mutate(relative_freq = n / sum(n)) %>%
    ungroup()

  # —————————— 【颜色设置】 ——————————
  if (is.factor(meta_data[[cell_type_col]])) {
    ct_levels <- levels(meta_data[[cell_type_col]])
  } else {
    ct_levels <- unique(meta_data[[cell_type_col]])
  }

  n_cell_types <- length(ct_levels)

  if (is.null(palette)) {
    palette <- scales::hue_pal()(n_cell_types)
  } else if (length(palette) < n_cell_types) {
    palette <- scales::hue_pal()(n_cell_types)
  }
  if (is.null(names(palette))) {
    names(palette) <- ct_levels
  }

  # —————————— 【绘图参数调整】 ——————————

  # ↑ 修改点2: 这里控制柱子的物理宽度
  # 0.4 是标准，0.6 会显得很宽很敦实，最大建议不要超过 0.8
  bar_width <- 0.5

  plot_obj <- ggplot(
    ratio_df,
    aes(
      x = !!sym(group_col),
      y = relative_freq,
      fill = !!sym(cell_type_col),
      stratum = !!sym(cell_type_col),
      alluvium = !!sym(cell_type_col)
    )
  ) +
    # 1. 连接带 (Flow): 曲线
    geom_flow(
      width = bar_width, alpha = 0.8,
      color = "black", size = 0.3
    ) +

    # 2. 柱子 (Col): 宽度与 Flow 保持一致
    geom_col(width = bar_width, color = "black", size = 0.25) +

    # 3. 标签与主题
    labs(x = NULL, y = "Relative Proportion", fill = "Cell Type") +
    scale_fill_manual(values = palette, drop = !drop_unused) +
    scale_x_discrete(drop = FALSE) +
    scale_y_continuous(expand = c(0, 0), labels = scales::percent) +
    theme_minimal(base_size = 14) +
    theme(
      panel.grid = element_blank(),
      axis.text.y = element_blank(),
      axis.text.x = element_text(color = "black", face = "bold", size = 12, margin = margin(t = 5)),
      axis.ticks = element_blank(),
      legend.position = "right" # 如果图变扁了，图例放右边比较不占高度
    )

  # —————————— 【保存】 ——————————
  if (!is.null(output_file)) {
    if (!dir.exists(dirname(output_file))) dir.create(dirname(output_file), recursive = TRUE)
    # 这里的 width 和 height 决定了最终图片的“长宽比”
    ggsave(filename = output_file, plot = plot_obj, width = width, height = height, dpi = dpi)
  }

  return(plot_obj)
}


#' Ultimate UMAP/t-SNE Visualization for Single-Cell Data
#'
#' @description
#' 一个高度定制化的单细胞降维可视化函数，支持自动切换两种主流审美风格（Seurat 极简素描风 vs Scanpy 工业风）。
#' 内置了自动 Medoid 中心计算、智能标签避让、悬浮坐标轴等高级绘图特性。
#'
#' @param scedata A Seurat object. 输入的 Seurat 对象。
#' @param reduction Character. 指定降维方式 (如 "umap", "tsne", "pca")。
#'   如果为 NULL (默认)，将优先查找 "umap.harmony"，其次查找 "umap"。
#' @param group Character. meta.data 中用于分组着色的列名 (默认 "orig.ident")。
#' @param palette Vector. 颜色向量。支持命名或非命名向量。
#' @param style Character. 绘图风格，可选：
#'   \itemize{
#'     \item \code{"seurat"}: 极简素描风 (默认)。无边框、悬浮 L 型坐标轴、无图例、白色描边标签。
#'     \item \code{"scanpy"}: 工业风。实心黑框、右侧图例、左上角显示细胞总数、无坐标轴刻度。
#'   }
#' @param order_levels Vector. 指定分组的因子顺序 (Levels)。若为 NULL，则按出现顺序或默认因子顺序。
#' @param label_centers Logical. 是否显示细胞群的文本标签 (默认 TRUE)。采用 Medoid 算法计算中心，并强制居中显示。
#' @param label_size Numeric. 标签文字的大小 (默认 3)。
#' @param pt_size Numeric. 散点的大小 (默认 0.1)。
#' @param border_size Numeric. 线条粗细 (默认 1)。
#'   在 "seurat" 风格下控制 L 型轴的粗细；在 "scanpy" 风格下控制矩形边框的粗细。
#' @param show_cell_count Logical. 是否显示细胞总数 (默认 TRUE)。仅在 \code{style = "scanpy"} 时生效，显示在左上角。
#' @param family Character. 图中所有文字的字体族 (默认 "Arial")。
#' @param drop_unused Logical. 是否在图例中丢弃未使用的因子水平 (默认 TRUE)。
#' @param seed Integer. 随机种子 (默认 1)，用于固定 ggrepel 标签的位置。
#' @param file Character. 输出文件路径 (如 "plot.png")。若为 NULL 则不保存。
#' @param width Numeric. 输出图片的宽度 (英寸)，默认 8。
#' @param height Numeric. 输出图片的高度 (英寸)，默认 6。
#' @param dpi Integer. 输出图片的分辨率，默认 300。
#'
#' @return A ggplot object. 返回 ggplot 图形对象。
#' @export
#'
# umap plot
plot_dimensional_reduction <- function(
    seurat_obj,
    reduction = NULL,
    group_col = "orig.ident",
    palette,
    style = "seurat", # 可选 "seurat" 或 "scanpy"
    order_levels = NULL,
    label_centers = TRUE,
    label_size = 3,
    pt_size = 0.1,
    border_size = 1,
    show_cell_count = TRUE, # Scanpy 风格显示细胞数
    family = "Arial",
    drop_unused = TRUE,
    seed = 1,
    output_file = NULL, width = 6, height = 6, dpi = 300,
    ...) {
  legacy_args <- map_legacy_args(
    list(...),
    c(
      group = "group_col",
      file = "output_file"
    ),
    "plot_dimensional_reduction"
  )
  if (missing(group_col) && !is.null(legacy_args$group_col)) group_col <- legacy_args$group_col
  if (missing(output_file) && !is.null(legacy_args$output_file)) output_file <- legacy_args$output_file
  suppressPackageStartupMessages({
    library(ggplot2)
    library(dplyr)
    library(ggrepel)
    library(grid)
    library(scales)
  })

  # =======================================================
  # 1. 数据准备
  # =======================================================
  red_name <- reduction
  if (is.null(red_name)) {
    if ("umap.harmony" %in% names(seurat_obj@reductions)) {
      red_name <- "umap.harmony"
    } else if ("umap" %in% names(seurat_obj@reductions)) {
      red_name <- "umap"
    } else {
      stop("自动查找失败，请使用 'reduction' 参数指定。")
    }
  }

  if (!red_name %in% names(seurat_obj@reductions)) {
    stop(paste0("Seurat 对象中不存在名为 '", red_name, "' 的降维数据。"))
  }

  red_obj <- seurat_obj@reductions[[red_name]]
  red_data <- red_obj@cell.embeddings

  # 处理一下可能的 key 名字
  axis_key <- gsub("_$", "", red_obj@key)
  if (axis_key == "umap.harmony") axis_key <- "UMAP"

  embedding_df <- as.data.frame(red_data)
  if (ncol(embedding_df) < 2) stop(paste0(red_name, " 维度 < 2。"))
  # 强制重命名为 Dim_1 和 Dim_2 以便后续引用
  colnames(embedding_df)[1:2] <- c("Dim_1", "Dim_2")

  if (!(group_col %in% colnames(seurat_obj@meta.data))) {
    stop("meta.data 中不存在列：", group_col)
  }
  embedding_df$group <- seurat_obj@meta.data[[group_col]]

  if (!is.null(order_levels)) {
    embedding_df$group <- factor(embedding_df$group, levels = order_levels)
  } else if (is.factor(embedding_df$group)) {
    embedding_df$group <- droplevels(embedding_df$group)
  } else {
    embedding_df$group <- factor(embedding_df$group, levels = unique(embedding_df$group))
  }

  # =======================================================
  # [修复部分] 计算中心点
  # =======================================================
  # 错误原因：rename 函数被 masked。
  # 修复方案：在 select 中直接重命名，或者显式使用 dplyr::rename
  center_df <- embedding_df %>%
    group_by(group) %>%
    mutate(
      med_x = median(Dim_1),
      med_y = median(Dim_2),
      dist_to_center = (Dim_1 - med_x)^2 + (Dim_2 - med_y)^2
    ) %>%
    slice_min(dist_to_center, n = 1, with_ties = FALSE) %>%
    # --- 修改开始 ---
    # 直接在 select 中把 Dim_1 赋值给 x，跳过 rename 函数
    dplyr::select(group, x = Dim_1, y = Dim_2) %>%
    # --- 修改结束 ---
    ungroup()

  # =======================================================
  # 2. 基础绘图
  # =======================================================
  plot_obj <- ggplot(embedding_df, aes(Dim_1, Dim_2, color = group)) +
    geom_point(size = pt_size) +
    scale_color_manual(values = palette, drop = drop_unused, na.value = "grey80")

  # =======================================================
  # 3. 风格分流
  # =======================================================

  x_range <- max(embedding_df$Dim_1) - min(embedding_df$Dim_1)
  y_range <- max(embedding_df$Dim_2) - min(embedding_df$Dim_2)

  if (style == "seurat") {
    # >>>>>>>>>>>>>>>>>> 风格 A: Seurat 极简素描风 <<<<<<<<<<<<<<<<<<
    axis_len_x <- x_range * 0.1
    axis_len_y <- y_range * 0.1
    origin_x <- min(embedding_df$Dim_1) - x_range * 0.05
    origin_y <- min(embedding_df$Dim_2) - y_range * 0.05
    lab_x <- paste0("Umap", "_1")
    lab_y <- paste0("Umap", "_2")

    plot_obj <- plot_obj +
      theme_void() +
      labs(color = NULL) +
      theme(
        legend.position = "none",
        plot.margin     = margin(20, 20, 20, 20)
      ) +
      guides(color = guide_legend(override.aes = list(size = 4))) +
      annotate("segment",
        x = origin_x, xend = origin_x + axis_len_x, y = origin_y, yend = origin_y,
        colour = "black", size = 0.4, arrow = arrow(length = unit(0.1, "cm"), type = "closed")
      ) +
      annotate("segment",
        x = origin_x, xend = origin_x, y = origin_y, yend = origin_y + axis_len_y,
        colour = "black", size = 0.4, arrow = arrow(length = unit(0.1, "cm"), type = "closed")
      ) +
      annotate("text",
        x = origin_x + axis_len_x / 2, y = origin_y - y_range * 0.03,
        label = lab_x, color = "black", size = 2, family = family
      ) +
      annotate("text",
        x = origin_x - x_range * 0.03, y = origin_y + axis_len_y / 2,
        label = lab_y, color = "black", size = 2, angle = 90, family = family
      ) +
      coord_cartesian(clip = "off")
  } else if (style == "scanpy") {
    # >>>>>>>>>>>>>>>>>> 风格 B: Scanpy 工业风 <<<<<<<<<<<<<<<<<<

    title_text <- if (show_cell_count) paste0(scales::comma(nrow(embedding_df)), " cells") else NULL

    plot_obj <- plot_obj +
      theme_classic() +
      labs(x = NULL, y = NULL, title = title_text, color = NULL) +

      theme(
        panel.border = element_rect(colour = "black", fill = NA, linewidth = border_size),
        axis.line = element_blank(),
        axis.text = element_blank(),
        axis.ticks = element_blank(),
        axis.title = element_blank(),
        legend.position = "right",
        legend.title = element_blank(),
        legend.text = element_text(size = 10, family = family),
        plot.title = element_text(size = 12, face = "bold", family = family, hjust = 0),
        plot.title.position = "panel",
        aspect.ratio = 1,
        plot.margin = margin(10, 10, 10, 10)
      ) +
      guides(color = guide_legend(override.aes = list(size = 4)))
  } else {
    stop("style 参数错误：只能是 'seurat' 或 'scanpy'")
  }

  # =======================================================
  # 4. 细胞 Label
  # =======================================================
  if (label_centers) {
    set.seed(seed)
    plot_obj <- plot_obj + ggrepel::geom_text_repel(
      data = center_df,
      aes(x = x, y = y, label = group),
      color = "black",
      bg.color = "white",
      bg.r = 0.1,
      show.legend = FALSE,
      size = label_size,
      family = family,
      point.padding = 0,
      box.padding = 0,
      min.segment.length = Inf,
      force = 0.5,
      max.overlaps = Inf
    )
  }

  if (!is.null(output_file)) {
    ggsave(filename = output_file, plot = plot_obj, width = width, height = height, dpi = dpi, limitsize = FALSE)
  }
  return(plot_obj)
}



plot_dotplot_basic <- function(object, markers, output_file = NULL, ...) {
  legacy_args <- map_legacy_args(
    list(...),
    c(outfile = "output_file"),
    "plot_dotplot_basic"
  )
  if (missing(output_file) && !is.null(legacy_args$output_file)) output_file <- legacy_args$output_file
  suppressPackageStartupMessages({
    library(Seurat)
    library(ggplot2)
  })

  # 基因交集（按你输入顺序）
  valid_genes <- intersect(markers, rownames(object))
  if (!length(valid_genes)) stop("No markers found in object.")

  # 原生 DotPlot（不加 slot/scale 等易踩坑的参数）
  dotplot_obj <- Seurat::DotPlot(object, features = rev(valid_genes))
  plot_df <- dotplot_obj$data[, c("id", "features.plot", "pct.exp", "avg.exp.scaled", "avg.exp")]

  # 颜色列：有 avg.exp.scaled 用它，否则退回 avg.exp
  color_col <- if ("avg.exp.scaled" %in% names(plot_df)) "avg.exp.scaled" else "avg.exp"
  color_name <- if (color_col == "avg.exp.scaled") "Average expression (Z)" else "Average expression"

  plot_obj <- ggplot(plot_df, aes(x = id, y = features.plot)) +
    geom_point(aes(fill = .data[[color_col]], size = pct.exp),
      color = "black", shape = 21, stroke = 0.5
    ) +
    xlab("") +
    ylab("") +
    scale_fill_gradientn(
      colors = c("#225EA8", "#FFFFFF", "#B73779"),
      name = color_name
    ) +
    scale_size(
      range = c(0, 6), limits = c(0, 100),
      breaks = c(0, 20, 40, 60, 80, 100),
      name = "Percent expressing"
    ) +
    theme(
      text = element_text(size = 10),
      panel.grid.major = element_line(colour = "grey90", linewidth = 0.2),
      panel.grid.minor = element_blank(),
      panel.background = element_blank(),
      axis.line = element_line(colour = "black"),
      axis.text.x = element_text(angle = 90, vjust = 0.5, hjust = 1, face = "bold", size = 7, family = "Arial"),
      axis.text.y = element_text(vjust = 0.5, hjust = 1, face = "bold", size = 7, family = "Arial"),
      legend.position = "right",
      legend.title = element_text(size = 10, face = "bold")
    ) +
    guides(
      size = guide_legend(
        title.position = "top", title.hjust = 0.5,
        ncol = 1, byrow = TRUE, override.aes = list(stroke = 0.4)
      ),
      fill = guide_colourbar(title.position = "top", title.hjust = 0.5)
    )

  if (!is.null(output_file)) {
    ggsave(output_file,
      plot = plot_obj, width = 5, height = 7, dpi = 300,
      device = grDevices::cairo_pdf
    )
  }
  plot_obj
}

# 细胞类型内分组差异分析，并按 comparison 组织输出文件与返回结果。
run_pairwise_de_by_celltype <- function(seurat_obj,
                                cell_type_col = "cell.type",
                                group_col = "group",
                                comparisons = NULL,
                                idens = NULL,
                                findmarkers.params = list(
                                  test.use = "wilcox",
                                  min.pct = 0.1,
                                  logfc.threshold = 0.25,
                                  only.pos = FALSE,
                                  verbose = FALSE
                                ),
                                out_dir = file.path(getwd(), "Difference"),
                                save_each_cell = TRUE,
                                save_combined_per_comp = TRUE,
                                p_adj_method = "BH",
                                padj_cutoff = NULL,
                                return_list = TRUE,
                                verbose = TRUE,
                                ...) {
  legacy_args <- map_legacy_args(
    list(...),
    c(
      cell_col = "cell_type_col",
      outdir = "out_dir"
    ),
    "run_pairwise_de_by_celltype"
  )
  if (missing(cell_type_col) && !is.null(legacy_args$cell_type_col)) cell_type_col <- legacy_args$cell_type_col
  if (missing(out_dir) && !is.null(legacy_args$out_dir)) out_dir <- legacy_args$out_dir

  if (!requireNamespace("Seurat", quietly = TRUE)) stop("需要 Seurat 包，请先安装并加载。")
  # 检查 meta 列是否存在
  meta_data <- seurat_obj@meta.data
  if (!(cell_type_col %in% colnames(meta_data))) stop("找不到 cell_type_col：", cell_type_col)
  if (!(group_col %in% colnames(meta_data))) stop("找不到 group_col：", group_col)

  # 生成 gene_anno.group（细胞类型_组别），并设为 Idents（若已经存在则覆盖/使用）
  seurat_obj$gene_anno.group <- paste0(as.character(meta_data[[cell_type_col]]), "_", as.character(meta_data[[group_col]]))
  Seurat::Idents(seurat_obj) <- "gene_anno.group"

  # 获得组别与细胞类型集合
  unique_cells <- unique(as.character(meta_data[[cell_type_col]]))
  unique_groups <- unique(as.character(meta_data[[group_col]]))

  # 生成 comparisons（若用户未提供但提供了 idens）
  if (is.null(comparisons)) {
    if (is.null(idens)) {
      if (length(unique_groups) < 2) stop("组别少于2，无法比较；请传入 comparisons 或 idens。")
      idens <- unique_groups
    }
    # 自动两两比较（只生成上三角避免重复）：例如 A,B,C -> B_vs_A, C_vs_A, C_vs_B
    comparisons <- list()
    for (i in seq_along(idens)) {
      for (j in seq_len(i - 1)) {
        comparisons[[length(comparisons) + 1]] <- list(
          name = paste0(idens[i], "_VS_", idens[j]),
          id1 = idens[i],
          id2 = idens[j]
        )
      }
    }
    if (length(comparisons) == 0) stop("未能生成任何 comparisons，请确认 idens 至少长度为2。")
  }

  # 准备返回容器
  all_results <- list()

  # 循环 comparisons
  for (comp in comparisons) {
    comp_name <- comp$name
    id1 <- comp$id1
    id2 <- comp$id2
    if (verbose) message(">> 开始比较: ", comp_name)

    comp_outdir <- file.path(out_dir, comp_name)
    if (!is.null(out_dir) && !dir.exists(comp_outdir)) dir.create(comp_outdir, recursive = TRUE, showWarnings = FALSE)

    all_results[[comp_name]] <- list()
    # 逐细胞类型做 FindMarkers
    for (cell in unique_cells) {
      ident1 <- paste0(cell, "_", id1)
      ident2 <- paste0(cell, "_", id2)
      out_file_cell <- file.path(comp_outdir, paste0(cell, ".csv"))

      # 检查 identity level 是否存在
      id_levels <- levels(Seurat::Idents(seurat_obj))
      if (!(ident1 %in% id_levels) || !(ident2 %in% id_levels)) {
        warn_msg <- paste0(
          "Skipped: ", cell, " (缺少身份: ",
          ifelse(!(ident1 %in% id_levels), ident1, ""),
          ifelse(!(ident2 %in% id_levels), paste0(" ", ident2), ""), ")"
        )
        if (verbose) message("  - ", warn_msg)
        # 写说明文件（若需要保存）
        if (!is.null(out_dir) && save_each_cell) writeLines(warn_msg, con = out_file_cell)
        all_results[[comp_name]][[cell]] <- data.frame(message = warn_msg, stringsAsFactors = FALSE)
        next
      }

      # 运行 FindMarkers 并捕获错误
      marker_results <- tryCatch(
        {
          do.call(Seurat::FindMarkers, c(
            list(
              object = seurat_obj,
              ident.1 = ident1,
              ident.2 = ident2
            ),
            findmarkers.params
          ))
        },
        error = function(e) {
          err_msg <- paste0("ERROR on ", cell, " (", ident1, " vs ", ident2, "): ", e$message)
          if (verbose) message("  - ", err_msg)
          return(structure(data.frame(message = err_msg, stringsAsFactors = FALSE), error = TRUE))
        }
      )

      # 处理返回结果
      if (is.data.frame(marker_results) && !isTRUE(attr(marker_results, "error"))) {
        if (nrow(marker_results) > 0) {
          result_df <- cbind(gene = rownames(marker_results), marker_results)
          rownames(result_df) <- NULL
          # 添加 padj（若没有 p_val_adj，则计算）
          if (!("p_val_adj" %in% colnames(result_df))) {
            if ("p_val" %in% colnames(result_df)) {
              result_df$p_val_adj <- p.adjust(result_df$p_val, method = p_adj_method)
            } else {
              result_df$p_val_adj <- NA
            }
          }
        } else {
          result_df <- data.frame(
            message = paste0("No markers for ", cell, " (", ident1, " vs ", ident2, ")"),
            stringsAsFactors = FALSE
          )
        }
      } else {
        # 错误对象
        if (is.data.frame(marker_results) && !is.null(marker_results$message)) {
          result_df <- marker_results
        } else {
          result_df <- data.frame(message = paste0("Unknown error for ", cell), stringsAsFactors = FALSE)
        }
      }

      # 保存单细胞类型文件（可选）
      if (!is.null(out_dir) && save_each_cell) {
        # 根据 padj_cutoff 过滤后写文件（如果指定了 padj_cutoff）
        export_df <- result_df
        if (!is.null(padj_cutoff) && "p_val_adj" %in% colnames(result_df)) {
          if (nrow(result_df) > 0 && !"message" %in% colnames(result_df)) {
            export_df <- subset(result_df, p_val_adj < padj_cutoff)
          }
        }
        write.csv(export_df, out_file_cell, row.names = FALSE)
      }

      all_results[[comp_name]][[cell]] <- result_df
      if (verbose) message("  - 完成: ", comp_name, " / ", cell)
    } # end for each cell

    # 合并每个 comparison 下所有 celltype（可选）
    if (!is.null(out_dir) && save_combined_per_comp) {
      comb_list <- all_results[[comp_name]]
      # 仅合并那些为常规 marker 表的 data.frame（有 gene 列）
      df_list <- lapply(names(comb_list), function(cell_name) {
        cell_df <- comb_list[[cell_name]]
        if (is.data.frame(cell_df) && "gene" %in% colnames(cell_df)) {
          cell_df$cell_type <- cell_name
          return(cell_df)
        } else {
          return(NULL)
        }
      })
      df_list <- df_list[!sapply(df_list, is.null)]
      if (length(df_list) > 0) {
        combined_df <- do.call(rbind, df_list)
        # 按 padj_cutoff 再过滤（若指定）
        if (!is.null(padj_cutoff) && "p_val_adj" %in% colnames(combined_df)) {
          combined_df <- subset(combined_df, p_val_adj < padj_cutoff)
        }
        write.csv(combined_df, file.path(comp_outdir, paste0(comp_name, "_combined.csv")), row.names = FALSE)
      }
    }
  } # end for each comparison

  if (verbose) message("所有比较完成，输出目录：", out_dir)
  if (return_list) {
    return(all_results)
  } else {
    invisible(NULL)
  }
}

#' 对 Seurat 对象的所有细胞类型按指定分组进行差异分析
#' 并返回包含每种细胞类型差异基因列表的 R list
#'
#' @param seurat_obj Seurat 对象
#' @param cell_type_col 包含细胞类型注释的 metadata 列名 (例如 "cell_type")
#' @param group_col 包含实验分组信息的 metadata 列名 (例如 "condition")
#' @param ident_1 实验组名 (正的 logFC 代表在该组中上调)
#' @param ident_2 对照组名 (负的 logFC 代表在该组中上调)
#' @param out_dir 结果保存的目录路径
#' @param min_pct 基因在两组中任意一组的最小表达比例阈值
#' @param logfc_threshold Log2 差异倍数阈值
#' @param padj_threshold 校正后P值的显著性阈值，用于筛选最终存入list的基因
#' @param test_method 差异检验方法 (默认 "wilcox")
#' @param min_cells 单个分组内允许进行差异分析的最小细胞数
run_de_for_all_cell_types <- function(seurat_obj, cell_type_col, group_col,
                                  ident_1, ident_2, out_dir = "de_results",
                                  min_pct = 0.1, logfc_threshold = 0.25,
                                  padj_threshold = 0.05, only_pos = TRUE,
                                  test_method = "wilcox", min_cells = 10,
                                  ...) {
  legacy_args <- map_legacy_args(
    list(...),
    c(
      celltype_col = "cell_type_col",
      "ident.1" = "ident_1",
      "ident.2" = "ident_2",
      "min.pct" = "min_pct",
      "logfc.threshold" = "logfc_threshold",
      "padj.threshold" = "padj_threshold",
      "test.use" = "test_method",
      "min.cells" = "min_cells"
    ),
    "run_de_for_all_cell_types"
  )
  if (missing(cell_type_col) && !is.null(legacy_args$cell_type_col)) cell_type_col <- legacy_args$cell_type_col
  if (missing(ident_1) && !is.null(legacy_args$ident_1)) ident_1 <- legacy_args$ident_1
  if (missing(ident_2) && !is.null(legacy_args$ident_2)) ident_2 <- legacy_args$ident_2
  if (missing(min_pct) && !is.null(legacy_args$min_pct)) min_pct <- legacy_args$min_pct
  if (missing(logfc_threshold) && !is.null(legacy_args$logfc_threshold)) logfc_threshold <- legacy_args$logfc_threshold
  if (missing(padj_threshold) && !is.null(legacy_args$padj_threshold)) padj_threshold <- legacy_args$padj_threshold
  if (missing(test_method) && !is.null(legacy_args$test_method)) test_method <- legacy_args$test_method
  if (missing(min_cells) && !is.null(legacy_args$min_cells)) min_cells <- legacy_args$min_cells

  # Step 1: 创建输出目录
  dir.create(out_dir, showWarnings = FALSE, recursive = TRUE)

  # Step 2: 获取所有细胞类型
  cell_types <- as.character(unique(seurat_obj@meta.data[[cell_type_col]]))
  cell_types <- cell_types[!is.na(cell_types)]

  # Step 3: 初始化结果容器
  deg_list <- list()

  cat(sprintf("找到 %d 种细胞类型，准备开始差异分析...\n", length(cell_types)))

  for (cell_type in cell_types) {
    cat(sprintf("\n>>> 正在处理细胞类型: %s\n", cell_type))

    cell_type_cells <- rownames(seurat_obj@meta.data)[seurat_obj@meta.data[[cell_type_col]] == cell_type]
    seurat_subset <- seurat_obj[, cell_type_cells]

    group_counts <- table(seurat_subset@meta.data[[group_col]])

    if (!(ident_1 %in% names(group_counts)) || !(ident_2 %in% names(group_counts))) {
      cat(sprintf("  [跳过] 分组 %s 或 %s 在该细胞类型中缺失。\n", ident_1, ident_2))
      next
    }

    if (group_counts[ident_1] < min_cells || group_counts[ident_2] < min_cells) {
      cat(sprintf(
        "  [跳过] 细胞数量不足。%s: %d个, %s: %d个 (要求至少 %d 个)\n",
        ident_1, group_counts[ident_1], ident_2, group_counts[ident_2], min_cells
      ))
      next
    }

    Idents(seurat_subset) <- group_col

    # Step 4: 运行差异分析
    tryCatch(
      {
        markers <- FindMarkers(seurat_subset,
          ident.1 = ident_1,
          ident.2 = ident_2,
          min.pct = min_pct,
          logfc.threshold = logfc_threshold,
          only.pos = only_pos,
          test.use = test_method
        )

        if (nrow(markers) > 0) {
          markers$gene <- rownames(markers)
          markers$cell_type <- cell_type
          markers <- markers[, c("gene", "cell_type", "p_val", "avg_log2FC", "pct.1", "pct.2", "p_val_adj")]

          safe_cell_type_name <- gsub("[/\\*?<>|:]", "_", cell_type)
          file_name <- file.path(out_dir, sprintf("DEG_%s_%s_vs_%s.csv", safe_cell_type_name, ident_1, ident_2))
          markers <- filter(markers, p_val_adj < padj_threshold)
          write.csv(markers, file = file_name, row.names = FALSE)

          # Step 5: 提取显著差异基因
          sig_markers <- markers[!is.na(markers$p_val_adj) & markers$p_val_adj < padj_threshold, ]

          total_genes <- sig_markers$gene
          up_genes <- sig_markers$gene[sig_markers$avg_log2FC > 0]
          down_genes <- sig_markers$gene[sig_markers$avg_log2FC < 0]

          deg_list[[cell_type]] <- list(
            total = total_genes,
            up = up_genes,
            down = down_genes,
            Total = total_genes,
            Up = up_genes,
            Down = down_genes
          )

          cat(sprintf(
            "  [完成] 找到 %d 个显著差异基因 (上调: %d, 下调: %d)，已保存至 %s\n",
            length(total_genes), length(up_genes), length(down_genes), file_name
          ))
        } else {
          deg_list[[cell_type]] <- list(
            total = character(0),
            up = character(0),
            down = character(0),
            Total = character(0),
            Up = character(0),
            Down = character(0)
          )
          cat("  [完成] 未找到符合阈值的差异基因。\n")
        }
      },
      error = function(e) {
        cat(sprintf("  [错误] 处理 %s 时发生报错: %s\n", cell_type, e$message))
        deg_list[[cell_type]] <- list(
          total = character(0),
          up = character(0),
          down = character(0),
          Total = character(0),
          Up = character(0),
          Down = character(0)
        )
      }
    )
  }

  cat("\n>>> 所有细胞类型的差异分析已结束！\n")
  return(deg_list) # 返回存储基因的 list
}

RunAllCellTypesDE <- run_de_for_all_cell_types

# ==============================================================================
# CellChat Workflow
# ==============================================================================

#' Run Automated CellChat Comparison Pipeline
#'
#' @description
#' 自动化执行多分组 CellChat 对比分析流程：
#' 数据库构建 -> 对象拆分 -> 预处理 -> 独立分析 -> 中心性计算 -> 对象合并。
#'
#' @param seurat_obj A Seurat object. 必须包含分组和细胞类型注释。
#' @param group_col Character. 分组列名 (如 "group", "stim")。
#' @param cell_type_col Character. 细胞类型列名 (如 "cell_type")。
#' @param species Character. "mouse" 或 "human"。
#' @param db_types Vector. CellChatDB 类型子集。
#' @param min_cells Integer. 过滤阈值，默认为 10。
#' @param workers Integer. 并行核心数，默认为 4。
#'
#' @return List (chat_list, merged_chat)
run_cellchat_comparison <- function(
    seurat_obj,
    group_col = "group",
    cell_type_col = "cell.type",
    species = "human",
    db_types = c("Secreted Signaling", "ECM-Receptor", "Cell-Cell Contact"),
    min_cells = 10,
    workers = 4,
    ...) {
  legacy_args <- map_legacy_args(
    list(...),
    c(
      celltype_col = "cell_type_col",
      "min.cells" = "min_cells"
    ),
    "run_cellchat_comparison"
  )
  if (missing(cell_type_col) && !is.null(legacy_args$cell_type_col)) cell_type_col <- legacy_args$cell_type_col
  if (missing(min_cells) && !is.null(legacy_args$min_cells)) min_cells <- legacy_args$min_cells

  # Step 1: 准备数据库
  message(paste0(">>> [1/4] 正在准备 CellChatDB (", species, ")..."))
  raw_db <- if (species == "mouse") CellChatDB.mouse else CellChatDB.human

  subset_databases <- lapply(db_types, function(db_type) subsetDB(raw_db, search = db_type, key = "annotation"))

  db_merged <- list(
    interaction = bind_rows(lapply(subset_databases, function(db_entry) db_entry$interaction)),
    complex = bind_rows(lapply(subset_databases, function(db_entry) db_entry$complex)),
    geneInfo = bind_rows(lapply(subset_databases, function(db_entry) db_entry$geneInfo))
  )

  # 去重
  db_merged$interaction <- distinct(db_merged$interaction)
  db_merged$complex <- distinct(db_merged$complex)
  db_merged$geneInfo <- distinct(db_merged$geneInfo)

  db_final <- subset_databases[[1]]
  db_final$interaction <- db_merged$interaction
  db_final$complex <- db_merged$complex
  db_final$geneInfo <- db_merged$geneInfo

  # Step 2: 拆分与预处理
  if (!group_col %in% colnames(seurat_obj@meta.data)) stop(paste0(group_col, " 不在 meta.data 中"))
  groups <- sort(unique(seurat_obj@meta.data[[group_col]]))
  message(">>> 检测到分组: ", paste(groups, collapse = ", "))

  process_single_group <- function(group_name) {
    message("   -> 处理分组: ", group_name)
    cells_to_keep <- rownames(seurat_obj@meta.data)[seurat_obj@meta.data[[group_col]] == group_name]
    subset_obj <- subset(seurat_obj, cells = cells_to_keep)

    # 修复 Idents
    if (cell_type_col != "ident") {
      if (!cell_type_col %in% colnames(subset_obj@meta.data)) stop("细胞类型列不存在")
      subset_obj <- SetIdent(subset_obj, value = subset_obj@meta.data[[cell_type_col]])
    }
    subset_obj[[cell_type_col]] <- Idents(subset_obj)

    # V5 兼容
    if (exists("JoinLayers") && is.function(JoinLayers)) subset_obj <- JoinLayers(subset_obj)

    # 创建对象
    cellchat_obj <- createCellChat(object = subset_obj, group.by = cell_type_col)
    cellchat_obj@DB <- db_final

    # 并行设置
    if (workers > 1) future::plan("multisession", workers = workers)

    # 标准流程
    cellchat_obj <- cellchat_obj %>%
      subsetData() %>%
      identifyOverExpressedGenes() %>%
      identifyOverExpressedInteractions() %>%
      computeCommunProb(population.size = TRUE) %>%
      filterCommunication(min.cells = min_cells) %>%
      computeCommunProbPathway() %>%
      aggregateNet()

    cellchat_obj <- netAnalysis_computeCentrality(cellchat_obj)
    cellchat_obj@meta$group <- group_name
    return(cellchat_obj)
  }

  # Step 3: 循环执行
  chat_list <- lapply(groups, function(group_name) {
    tryCatch(process_single_group(group_name), error = function(e) {
      message("!!! 分组 ", group_name, " 失败: ", e$message)
      return(NULL)
    })
  })

  names(chat_list) <- groups
  chat_list <- chat_list[!sapply(chat_list, is.null)]

  if (length(chat_list) == 0) stop("所有分组处理均失败。")

  # Step 4: 合并对象
  message(">>> [4/4] 正在合并 CellChat 对象...")
  merged_chat <- NULL
  if (length(chat_list) > 1) {
    merged_chat <- mergeCellChat(chat_list, add.names = names(chat_list))
  } else {
    warning("只有一个分组成功，无法进行 mergeCellChat。")
    merged_chat <- chat_list[[1]] # 这种情况下返回单个对象
  }

  message(">>> 分析流程完成！")
  return(list(chat_list = chat_list, merged_chat = merged_chat))
}

# ==============================================================================
# 核心函数 2: 批量绘图
# ==============================================================================

#' 批量保存 CellChat 气泡图
#'
#' @description
#' 遍历所有细胞类型，生成该细胞类型与其他所有细胞类型的比较气泡图。
#' 自动处理文件名中的非法字符。
#'
#' @param object 合并后的 CellChat 对象。
#' @param output_dir 输出目录。
#' @param comparison 比较组别索引，例如 c(1, 2)。
#' @param width 图片宽度。
#' @param height 图片高度。
#' @param file_suffix 文件后缀。
save_cellchat_bubble_plots <- function(object, output_dir, comparison = c(1, 2), width = 12, height = 10, file_suffix = "_B_vs_A") {
  if (!dir.exists(output_dir)) dir.create(output_dir, recursive = TRUE)
  if (substr(output_dir, nchar(output_dir), nchar(output_dir)) != "/") output_dir <- paste0(output_dir, "/")

  # 获取细胞类型
  if (!is.null(object@meta$ident)) {
    cell_types <- unique(object@meta$ident)
  } else {
    cell_types <- levels(object@idents)
  }

  message(paste0(">>> 开始绘图，共 ", length(cell_types), " 种细胞类型..."))

  for (i in seq_along(cell_types)) {
    current_cell_name <- as.character(cell_types[i])
    safe_name <- gsub("[^[:alnum:]]", "_", current_cell_name) # 文件名清洗
    comparison_groups <- setdiff(seq_along(cell_types), i) # 设定 Targets

    tryCatch(
      {
        plot_obj <- netVisual_bubble(object,
          sources.use = i,
          targets.use = comparison_groups,
          comparison = comparison,
          angle.x = 90,
          remove.isolate = FALSE
        )

        filename_base <- paste0(output_dir, safe_name, file_suffix)

        # 保存两种格式
        ggsave(paste0(filename_base, ".pdf"), plot = plot_obj, height = height, width = width, dpi = 300)
        ggsave(paste0(filename_base, ".png"), plot = plot_obj, height = height, width = width, dpi = 300)

        message(paste("   ✅ Saved:", current_cell_name))
      },
      error = function(e) {
        message(paste("   ❌ Error:", current_cell_name, "-", e$message))
      }
    )
  }
  message(">>> 绘图全部完成。")
}

# ==============================================================================
# 整合函数 (Wrapper): 一键运行分析 + 绘图
# ==============================================================================

#' 一键执行 CellChat 分析与绘图全流程
#'
#' @description
#' 这是对 run_cellchat_comparison 和 save_cellchat_bubble_plots 的封装。
#'
#' @param seurat_obj Seurat 对象
#' @param output_dir 图片输出路径
#' @param group_col 分组列名
#' @param cell_type_col 细胞类型列名
#' @param species 物种 ("human"/"mouse")
#' @param comparison_index 需要比较的组别索引，默认 c(1, 2) (即比较第1组和第2组)
#' @param ... 其他传递给 pipeline 的参数 (如 min_cells, workers)
#'
#' @return 返回包含 chat_list 和 merged_chat 的结果列表
#' @export
run_cellchat_workflow <- function(
    seurat_obj,
    output_dir,
    group_col = "group",
    cell_type_col = "cell.type",
    species = "human",
    comparison_index = c(1, 2),
    ...) {
  message("========================================================")
  message("STEP 1: 运行 CellChat 分析流程")
  message("========================================================")

  workflow_result <- run_cellchat_comparison(
    seurat_obj = seurat_obj,
    group_col = group_col,
    cell_type_col = cell_type_col,
    species = species,
    ...
  )

  # 检查是否成功生成合并对象
  if (is.null(workflow_result$merged_chat)) {
    stop("合并对象生成失败，无法进行绘图。请检查之前的步骤。")
  }

  # 检查 comparison_index 是否越界
  num_groups <- length(workflow_result$chat_list)
  if (max(comparison_index) > num_groups) {
    stop(paste0("错误：尝试比较第 ", max(comparison_index), " 组，但实际只有 ", num_groups, " 个分组。"))
  }

  message("\n========================================================")
  message("STEP 2: 批量生成气泡图")
  message("========================================================")

  save_cellchat_bubble_plots(
    object = workflow_result$merged_chat,
    output_dir = output_dir,
    comparison = comparison_index
  )

  return(workflow_result)
}


#' 统计每个细胞类型变化剧烈的通路或配受体对
#'
#' @param merged_chat 合并后的 CellChat 对象
#' @param group_names 组名向量 c("Normal", "Tumor")
#' @param analysis_type 分析类型: "pathway" (通路级) 或 "lr_pair" (配受体对级)
#' @param top_n 每个细胞类型保留变化最大的前 N 个
#'
#' @return 一个数据框，展示 cell_type - target - log2_fc
get_cellchat_changes_by_celltype <- function(merged_chat,
                                      group_names = c("Normal", "Tumor"),
                                      analysis_type = "pathway",
                                      top_n = 5,
                                      ...) {
  legacy_args <- map_legacy_args(
    list(...),
    c(type = "analysis_type"),
    "get_cellchat_changes_by_celltype"
  )
  if (missing(analysis_type) && !is.null(legacy_args$analysis_type)) analysis_type <- legacy_args$analysis_type

  ctrl_grp <- group_names[1]
  exp_grp <- group_names[2]

  # 获取所有细胞类型
  cell_types <- rownames(merged_chat@net[[ctrl_grp]]$count)

  results_all <- list()

  # 1. 如果分析的是【通路 Pathway】级别
  if (analysis_type == "pathway") {
    pathways <- merged_chat@netP$pathways

    # 遍历每个细胞类型
    for (cell in cell_types) {
      cell_res <- list()

      for (pathway_name in pathways) {
        # 提取矩阵
        mat_ctrl <- tryCatch(merged_chat@netP[[ctrl_grp]]$prob[, , pathway_name], error = function(e) NULL)
        mat_exp <- tryCatch(merged_chat@netP[[exp_grp]]$prob[, , pathway_name], error = function(e) NULL)

        if (is.null(mat_ctrl) && is.null(mat_exp)) next
        if (is.null(mat_ctrl)) mat_ctrl <- matrix(0, nrow = length(cell_types), ncol = length(cell_types), dimnames = list(cell_types, cell_types))
        if (is.null(mat_exp)) mat_exp <- matrix(0, nrow = length(cell_types), ncol = length(cell_types), dimnames = list(cell_types, cell_types))

        # 计算该细胞作为 "发送者 (Outgoing)" 的强度和
        # outgoing = rowSum (这一行代表该细胞发出的)
        out_ctrl <- sum(mat_ctrl[cell, ])
        out_exp <- sum(mat_exp[cell, ])

        # 计算该细胞作为 "接收者 (Incoming)" 的强度和
        # incoming = colSum (这一列代表该细胞接收的)
        in_ctrl <- sum(mat_ctrl[, cell])
        in_exp <- sum(mat_exp[, cell])

        cell_res[[pathway_name]] <- data.frame(
          cell_type = cell,
          target = pathway_name,
          direction = c("Outgoing", "Incoming"),
          ctrl = c(out_ctrl, in_ctrl),
          exp = c(out_exp, in_exp)
        )
      }
      results_all[[cell]] <- bind_rows(cell_res)
    }
  }

  # 2. 如果分析的是【配受体 L-R Pair】级别
  else if (analysis_type == "lr_pair") {
    # 这部分计算量较大，简化为只计算 significant 的 pairs
    # CellChat 并没有像 netP 那样直接把 LR pair 存成三维数组方便提取
    # 这里我们利用 net (count/weight) 其实是所有 pair 的和，
    # 若要精准到 pair，需要去 @net$prob 里找
    # 鉴于复杂度，通常建议在 Pathway 级别做初筛，L-R 级别用 netVisual_bubble 单独画
    message("提示：L-R 级别全局扫描计算量巨大，建议先用 Pathway 级别锁定感兴趣通路。")
    return(NULL)
  }

  # 3. 汇总与筛选
  change_df <- bind_rows(results_all) %>%
    mutate(
      diff = exp - ctrl,
      log2_fc = log2((exp + 1e-6) / (ctrl + 1e-6))
    ) %>%
    # 过滤掉几乎没有通讯的 (噪音)
    filter(abs(diff) > 0.1) %>%
    group_by(cell_type, direction) %>%
    # 按变化幅度绝对值排序
    arrange(desc(abs(diff))) %>%
    slice_head(n = top_n) %>%
    ungroup()

  return(change_df)
}



#' 统计每个细胞类型变化剧烈的通路或配受体对
#'
#' @param merged_chat 合并后的 CellChat 对象
#' @param group_names 组名向量 c("Normal", "Tumor")
#' @param analysis_type 分析类型: "pathway" (通路级) 或 "lr_pair" (配受体对级)
#' @param top_n 每个细胞类型保留变化最大的前 N 个
#'
#' @return 一个数据框，展示 cell_type - target - log2_fc
#' @export
#'
summarize_cellchat_changes <- function(merged_chat,
                             group_names = c("Normal", "Tumor"),
                             analysis_type = "pathway",
                             top_n = 5,
                             ...) {
  legacy_args <- map_legacy_args(
    list(...),
    c(
      type = "analysis_type",
      "L-R" = "analysis_type"
    ),
    "summarize_cellchat_changes"
  )
  if (missing(analysis_type) && !is.null(legacy_args$analysis_type)) analysis_type <- legacy_args$analysis_type
  if (analysis_type == "L-R") analysis_type <- "lr_pair"

  ctrl_grp <- group_names[1]
  exp_grp <- group_names[2]

  # —————————— 【修复点1：更稳健地获取通路列表】 ——————————
  # 合并后的对象结构比较复杂，有时候 pathway 列表存在子列表里
  control_pathways <- merged_chat@netP[[ctrl_grp]]$pathways
  experiment_pathways <- merged_chat@netP[[exp_grp]]$pathways

  if (is.null(control_pathways)) control_pathways <- character(0)
  if (is.null(experiment_pathways)) experiment_pathways <- character(0)

  pathways <- union(control_pathways, experiment_pathways)

  if (length(pathways) == 0) {
    stop("未在对象中找到任何 Pathway 信息，请检查 merged_chat@netP 是否为空。")
  }
  # ——————————————————————————————————————————————————————

  # 获取所有细胞类型 (取并集以防两组细胞类型不完全一致)
  cells1 <- rownames(merged_chat@net[[ctrl_grp]]$count)
  cells2 <- rownames(merged_chat@net[[exp_grp]]$count)
  cell_types <- union(cells1, cells2)

  results_all <- list()

  message(">>> 正在扫描 ", length(pathways), " 条通路和 ", length(cell_types), " 种细胞类型...")

  if (analysis_type == "pathway") {
    for (cell in cell_types) {
      cell_res <- list()

      for (pathway_name in pathways) {
        # 提取矩阵 (使用 tryCatch 防止某些通路只在其中一组存在导致越界)
        mat_ctrl <- tryCatch(merged_chat@netP[[ctrl_grp]]$prob[, , pathway_name], error = function(e) NULL)
        mat_exp <- tryCatch(merged_chat@netP[[exp_grp]]$prob[, , pathway_name], error = function(e) NULL)

        # 如果两组都没这个通路，跳过
        if (is.null(mat_ctrl) && is.null(mat_exp)) next

        # 补全缺失矩阵为 0
        if (is.null(mat_ctrl)) {
          mat_ctrl <- matrix(0, nrow = length(cells1), ncol = length(cells1), dimnames = list(cells1, cells1))
        }
        if (is.null(mat_exp)) {
          mat_exp <- matrix(0, nrow = length(cells2), ncol = length(cells2), dimnames = list(cells2, cells2))
        }

        # 计算 Outgoing (发出的信号强度)
        # 需检查该 cell 是否存在于该组的矩阵中
        out_ctrl <- if (cell %in% rownames(mat_ctrl)) sum(mat_ctrl[cell, ]) else 0
        out_exp <- if (cell %in% rownames(mat_exp)) sum(mat_exp[cell, ]) else 0

        # 计算 Incoming (接收的信号强度)
        in_ctrl <- if (cell %in% colnames(mat_ctrl)) sum(mat_ctrl[, cell]) else 0
        in_exp <- if (cell %in% colnames(mat_exp)) sum(mat_exp[, cell]) else 0

        cell_res[[pathway_name]] <- data.frame(
          cell_type = cell,
          target = pathway_name,
          direction = c("Outgoing", "Incoming"),
          ctrl = c(out_ctrl, in_ctrl),
          exp = c(out_exp, in_exp)
        )
      }

      # 只有当该细胞有数据时才合并
      if (length(cell_res) > 0) {
        results_all[[cell]] <- bind_rows(cell_res)
      }
    }
  }

  # —————————— 【修复点2：空结果检查】 ——————————
  change_df <- bind_rows(results_all)

  if (nrow(change_df) == 0) {
    warning("计算结果为空。可能是组名不对，或者数据中没有显著的通路概率值。")
    return(NULL)
  }
  # ———————————————————————————————————————————

  change_df <- change_df %>%
    mutate(
      diff = exp - ctrl,
      log2_fc = log2((exp + 1e-6) / (ctrl + 1e-6))
    ) %>%
    group_by(cell_type, direction) %>%
    arrange(desc(abs(diff))) %>%
    slice_head(n = top_n) %>%
    ungroup()

  return(change_df)
}

run_batch_enrichment <- function(genes,
                             ref = "human",
                             kegg_gmt = NULL,
                             go_gmt = NULL,
                             reactome_gmt = NULL) {
  # 加载必要库
  suppressMessages({
    library(clusterProfiler)
    library(dplyr)
  })

  # 参数检查
  if (!is.character(genes) || length(genes) == 0) {
    stop("genes 参数必须为非空字符向量")
  }

  # 确保所有基因 symbol 为唯一且非 NA
  genes <- unique(na.omit(genes))

  # 初始化结果列表
  enrich_results <- list()

  # 通用富集分析函数（基于 SYMBOL）
  run_enrich <- function(term2gene) {
    enricher(
      gene = genes,
      minGSSize = 10,
      pvalueCutoff = 0.05,
      qvalueCutoff = 0.1,
      TERM2GENE = term2gene
    )
  }

  # KEGG
  if (!is.null(kegg_gmt)) {
    enrich_results$kegg <- run_enrich(kegg_gmt)
  }

  # GO
  if (!is.null(go_gmt)) {
    enrich_results$go <- run_enrich(go_gmt)
  }

  # Reactome
  if (!is.null(reactome_gmt)) {
    enrich_results$reactome <- run_enrich(reactome_gmt)
  }

  # 显著结果计数统计
  stats <- lapply(enrich_results, function(enrichment_obj) {
    if (is.null(enrichment_obj)) {
      return(0)
    }
    sum(enrichment_obj@result$p.adjust < 0.05, na.rm = TRUE)
  })

  # 返回最终结果
  list(
    results = enrich_results,
    stats = stats
  )
}

generate_batch_enrichment_reports <- function(deg_results,
                                    group_name,
                                    cell_type,
                                    kegg_gmt = NULL,
                                    go_gmt = NULL,
                                    reactome_gmt = NULL,
                                    p_cutoff = 0.05,
                                    logfc_cutoff = 1,
                                    top_n = 10,
                                    out_dir = "heal",
                                    ...) {
  legacy_args <- map_legacy_args(
    list(...),
    c(outdir = "out_dir"),
    "generate_batch_enrichment_reports"
  )
  if (missing(out_dir) && !is.null(legacy_args$out_dir)) out_dir <- legacy_args$out_dir

  library(dplyr)
  library(ggplot2)
  library(forcats)
  library(stringr)

  if (!dir.exists(out_dir)) dir.create(out_dir, recursive = TRUE)

  if (!"symbol" %in% colnames(deg_results)) {
    stop("差异表达表中必须包含名为 'symbol' 的列")
  }

  # 筛选显著基因
  deg_filtered <- deg_results %>%
    filter(!is.na(symbol)) %>%
    filter(abs(avg_log2FC) > logfc_cutoff & p_val_adj < p_cutoff)

  if (nrow(deg_filtered) == 0) {
    message(paste("⚠️", cell_type, "中无显著差异基因，跳过富集分析"))
    return(NULL)
  }

  gene_symbols <- unique(deg_filtered$symbol)

  enrich <- run_batch_enrichment(
    genes = gene_symbols,
    kegg_gmt = kegg_gmt,
    go_gmt = go_gmt,
    reactome_gmt = reactome_gmt
  )

  plot_list <- list()

  for (type in c("kegg", "go", "reactome")) {
    enrichment_obj <- enrich$results[[type]]
    if (!is.null(enrichment_obj) && nrow(enrichment_obj@result) > 0) {
      # 保存表格
      fname_csv <- file.path(out_dir, paste0(toupper(type), "_", group_name, "_", cell_type, ".csv"))
      write.csv(enrichment_obj@result, fname_csv, row.names = FALSE)
      message(paste("✅ 已保存", type, "富集结果:", fname_csv))

      # ========== 构建绘图数据框 ==========
      enrich_df <- enrichment_obj@result %>%
        arrange(p.adjust)

      if (type == "go") {
        # 处理 GO 富集结果
        enrich_df <- enrich_df %>%
          mutate(
            ONTOLOGY = sub("^GO", "", sub("_.*", "", ID)),
            Description = sub("^GO[A-Z]+_", "", Description) %>%
              str_replace_all("_", " ") %>%
              str_to_sentence() %>%
              stringr::str_wrap(width = 45) # 自动换行
          ) %>%
          group_by(ONTOLOGY) %>%
          slice_head(n = top_n) %>%
          ungroup() %>%
          mutate(
            Description = fct_reorder(Description, -p.adjust),
            ONTOLOGY = factor(ONTOLOGY, levels = c("BP", "CC", "MF"))
          )
      } else {
        # 处理 KEGG / Reactome 等非 GO 富集结果
        enrich_df <- enrich_df %>%
          slice_head(n = top_n) %>%
          mutate(
            Description = Description %>%
              str_replace_all("_", " ") %>%
              str_to_sentence() %>%
              stringr::str_wrap(width = 45),
            Description = fct_reorder(Description, -p.adjust)
          )
      }


      # ========== 绘图 ==========
      plot_obj <- ggplot(enrich_df, aes(x = Description, y = -log10(p.adjust))) +
        geom_bar(stat = "identity", fill = "#4daf4a") +
        coord_flip() +
        labs(
          title = paste(toupper(type), "-", cell_type, group_name),
          x = NULL, y = "-log10(p.adjust)"
        ) +
        theme_minimal(base_size = 13)

      if (type == "go") {
        # 定义配色方案
        ontology_colors <- c(
          BP = "#66c2a5", # 生物学过程
          CC = "#fc8d62", # 细胞组分
          MF = "#8da0cb" # 分子功能
        )

        # 按照你的需求绘图
        plot_obj <- ggplot(
          enrich_df,
          aes(
            x = -log10(pvalue), # 使用-log10(p_value)
            y = Description,
            fill = ONTOLOGY
          )
        ) +
          geom_bar(stat = "identity") +
          facet_grid(ONTOLOGY ~ ., scales = "free_y", space = "free_y") + # 添加分面
          theme(
            legend.title = element_blank(),
            plot.title = element_text(hjust = 0.5),
            axis.title = element_text(size = 15, colour = "black"),
            axis.text.x = element_text(size = 13, colour = "black", angle = 80, hjust = 1),
            axis.text.y = element_text(size = 15, colour = "black"),
            legend.text = element_text(size = 13, colour = "black"),
            panel.background = element_rect(fill = "white"),
            axis.line = element_line(colour = "black", size = 0.5),
            plot.margin = unit(c(0, 1, 1, 2), "cm"),
            strip.background = element_blank(), # 移除分面标签背景
            strip.text = element_text(size = 12, face = "bold") # 设置分面标签样式
          ) +
          labs(
            x = "-log10(p_value)",
            y = "Description"
          ) +
          scale_fill_manual(values = ontology_colors) +
          guides(fill = FALSE) # 移除图例，因为已经有了分面标签
      }

      # ========== 保存图像 ==========
      base_name <- file.path(out_dir, paste0("Barplot_", toupper(type), "_", group_name, "_", cell_type))

      ggsave(paste0(base_name, ".png"), plot_obj, width = 8, height = 10, dpi = 300)
      ggsave(paste0(base_name, ".pdf"), plot_obj, width = 8, height = 10, dpi = 300)
      message(paste("📊 图像已保存为 PNG 和 PDF：", base_name))

      plot_list[[type]] <- plot_obj
    } else {
      message(paste("⚠️", cell_type, "中无显著", toupper(type), "通路"))
    }
  }

  return(enrich_df)
}

#' @title 绘制自动富集的聚类热图 (V2)
#' @description
#' 1. 自动为每个 cluster 找 Top N Markers。
#' 2. 解决基因归属问题（一个基因只分配给 LogFC 最高的 cluster）。
#' 3. 对每个 cluster 运行 GOBP 和 KEGG 富集。
#' 4. 在热图右侧添加文本注释，显示 Top 5 GOBP 和 Top 3 KEGG 条目。
#' 5. 绘制 Z-score 标准化的平均表达热图。
#'
#' @param seurat_obj Seurat 对象。
#' @param group_by seurat_obj@meta.data 中用于分组的列名 (例如 "celltype")。
#' @param species "Homo_sapiens" (人类) 或 "Mus_musculus" (小鼠)。
#' @param n_top_markers 每个 cluster 提取多少个 Top Marker 基因用于分析和绘图。
#' @param ... 传递给 Seurat::FindAllMarkers 的额外参数 (例如 logfc.threshold, min.pct)。
#'
#' @return 一个 ComplexHeatmap 对象。
#'
plot_cluster_enrichment_heatmap <- function(
    seurat_obj,
    group_by,
    species = "Homo_sapiens",
    n_top_markers = 50,
    ...) {
  marker_args <- list(...)
  if ("group.by" %in% names(marker_args)) {
    if (missing(group_by)) {
      group_by <- marker_args[["group.by"]]
    }
    marker_args[["group.by"]] <- NULL
    warning(
      "plot_cluster_enrichment_heatmap 检测到旧参数名 `group.by`，已自动映射到 `group_by`。",
      call. = FALSE
    )
  }

  # Step 1: 加载依赖包
  suppressPackageStartupMessages({
    library(Seurat)
    library(clusterProfiler)
    library(dplyr)
    library(ComplexHeatmap)
    library(circlize)
    library(RColorBrewer)
  })

  # Step 2: 根据物种设置 OrgDb 和 KEGG organism
  if (species == "Homo_sapiens") {
    org_db <- "org.Hs.eg.db"
    kegg_org <- "hsa"
    suppressPackageStartupMessages(library(org.Hs.eg.db))
  } else if (species == "Mus_musculus") {
    org_db <- "org.Mm.eg.db"
    kegg_org <- "mmu"
    suppressPackageStartupMessages(library(org.Mm.eg.db))
  } else {
    stop("物种 (species) 必须是 'Homo_sapiens' 或 'Mus_musculus'")
  }

  # Step 3: 查找所有 markers
  message("Step 1: 正在运行 FindAllMarkers...")
  all_markers <- do.call(
    FindAllMarkers,
    c(
      list(
        object = seurat_obj,
        group.by = group_by,
        only.pos = TRUE
      ),
      marker_args
    )
  )

  if (nrow(all_markers) == 0) {
    stop("FindAllMarkers 未返回任何阳性 Marker，请检查参数 (例如 logfc.threshold)。")
  }

  # Step 4: 筛选 top markers 并解决基因归属
  message("Step 2: 筛选 Top ", n_top_markers, " 个 Marker 并解决基因归属...")

  top_markers_df <- all_markers %>%
    group_by(cluster) %>%
    slice_head(n = n_top_markers) %>%
    ungroup()

  gene_count_table <- table(top_markers_df$gene)
  duplicated_genes <- names(gene_count_table[gene_count_table > 1])

  non_dup_genes_df <- filter(top_markers_df, !gene %in% duplicated_genes)
  dup_genes_df <- filter(top_markers_df, gene %in% duplicated_genes)

  dup_genes_assigned_df <- dup_genes_df %>%
    group_by(gene) %>%
    arrange(desc(avg_log2FC)) %>%
    slice_head(n = 1) %>%
    ungroup()

  final_markers_df <- rbind(non_dup_genes_df, dup_genes_assigned_df)

  # Step 5: 对每个 cluster 的基因列表进行富集分析
  message("Step 3: 正在对 ", length(unique(final_markers_df$cluster)), " 个 Cluster 运行 GOBP 和 KEGG 富集...")

  gene_groups <- unique(final_markers_df$cluster)
  # 【修改点】这里我们存储格式化后的文本
  enrich_text_map <- list()

  for (group_name in gene_groups) {
    genes_in_group <- final_markers_df$gene[final_markers_df$cluster == group_name]

    if (length(genes_in_group) < 10) {
      enrich_text_map[[group_name]] <- "N/A (Marker 基因过少)"
      next
    }

    gene_id_map <- tryCatch(
      {
        bitr(genes_in_group, fromType = "SYMBOL", toType = "ENTREZID", OrgDb = org_db)
      },
      error = function(e) NULL
    )

    if (is.null(gene_id_map) || nrow(gene_id_map) == 0) {
      enrich_text_map[[group_name]] <- "N/A (基因 ID 无法转换)"
      next
    }

    # --- 运行富集 ---
    go_res <- tryCatch(
      {
        enrichGO(gene = gene_id_map$ENTREZID, OrgDb = org_db, ont = "BP", pvalueCutoff = 0.05, qvalueCutoff = 0.2, readable = TRUE)
      },
      error = function(e) NULL
    )

    kegg_res <- tryCatch(
      {
        enrichKEGG(gene = gene_id_map$ENTREZID, organism = kegg_org, pvalueCutoff = 0.05, qvalueCutoff = 0.2)
      },
      error = function(e) NULL
    )

    # --- 【修改点】提取 Top 5 GOBP 和 Top 3 KEGG ---
    go_df <- as.data.frame(go_res) %>%
      filter(p.adjust < 0.05) %>%
      arrange(p.adjust)
    kegg_df <- as.data.frame(kegg_res) %>%
      filter(p.adjust < 0.05) %>%
      arrange(p.adjust)

    # 提取 Top 5 GOBP
    top_go <- go_df %>%
      slice_head(n = 5) %>%
      pull(Description)
    if (length(top_go) == 0) {
      go_text <- "GOBP: N/A"
    } else {
      go_text <- paste0("GOBP:\n", paste0(" - ", top_go, collapse = "\n"))
    }

    # 提取 Top 3 KEGG
    top_kegg <- kegg_df %>%
      slice_head(n = 3) %>%
      pull(Description)
    if (length(top_kegg) == 0) {
      kegg_text <- "KEGG: N/A"
    } else {
      kegg_text <- paste0("KEGG:\n", paste0(" - ", top_kegg, collapse = "\n"))
    }

    # 合并为一个文本块
    final_text <- paste0(go_text, "\n\n", kegg_text)
    enrich_text_map[[group_name]] <- final_text

    message("  - ", group_name, " (", length(genes_in_group), " genes) -> Done")
  }

  # Step 6: 准备热图矩阵
  message("Step 4: 准备热图矩阵...")

  genes_to_plot <- final_markers_df$gene
  average_expression <- AverageExpression(
    seurat_obj,
    features = genes_to_plot,
    group.by = group_by,
    assays = "RNA"
  )
  expression_matrix <- average_expression$RNA
  scaled_expression <- t(scale(t(expression_matrix)))
  scaled_expression[is.na(scaled_expression)] <- 0

  # Step 7: 排序并创建行分割
  ordered_markers_df <- final_markers_df[match(rownames(scaled_expression), final_markers_df$gene), ]
  ordered_expression_matrix <- scaled_expression[ordered_markers_df$gene, ]

  # 【修改点】行分割现在基于 cluster 名称
  row_split_factor <- factor(ordered_markers_df$cluster, levels = gene_groups)

  # Step 8: 创建行注释
  message("Step 5: 创建富集文本注释...")

  # 获取按 cluster 顺序排列的富集文本
  # 必须确保顺序与 `gene_groups` (即 `levels(row_split_factor)`) 一致
  annotation_labels <- unlist(enrich_text_map[gene_groups])

  # 创建注释对象
  right_anno <- rowAnnotation(
    "Enrichment Terms" = anno_text(
      annotation_labels,
      gp = gpar(fontsize = 8),
      just = "left",
      location = unit(0.5, "npc") # 文本在注释框内左对齐
    ),
    annotation_name_side = "top",
    annotation_name_rot = 0,
    annotation_name_gp = gpar(fontsize = 10),
    width = unit(6, "cm") # 给注释留出足够宽度
  )

  # Step 9: 绘制 ComplexHeatmap
  message("Step 6: 绘制热图...")

  top_anno <- NULL

  # 定义热图颜色
  col_fun <- colorRamp2(c(-2, 0, 2), c("#2166AC", "white", "#B2182B"))

  # 【关键修改】
  # 我们不再创建两个对象 (ht_plot 和 right_anno) 然后用 + 拼接
  # 我们只创建一个 Heatmap 对象，并把 right_anno 作为参数传给 right_annotation

  ht_plot_final <- Heatmap(
    ordered_expression_matrix,
    name = "Z-Score",
    col = col_fun,

    # --- 列设置 ---
    cluster_columns = TRUE,
    show_column_names = TRUE,
    column_names_rot = 45,
    top_annotation = top_anno,

    # --- 行设置 ---
    cluster_rows = FALSE,
    show_row_names = FALSE,

    # --- 行分割 ---
    row_split = row_split_factor,
    row_title = NULL,
    row_title_rot = 0,
    row_title_gp = gpar(fontsize = 10),
    row_gap = unit(2, "mm"),

    # --- 【修改点在这里】 ---
    # 将之前创建的 right_anno 对象作为参数传递
    right_annotation = right_anno,
    heatmap_legend_param = list(title = "Z-Score", at = c(-2, 0, 2))
  )

  # 【修改点】
  # 直接绘制这个已经包含所有内容的 ht_plot_final 对象
  return(draw(ht_plot_final))
}

PlotClusterEnrichmentHeatmap_V2 <- plot_cluster_enrichment_heatmap





#' @title Export Seurat Object for Scanpy/Cell2Location (Sparse Format)
#'
#' @description
#' 高效导出 Seurat 对象及其元数据、降维坐标。
#' 生成 Matrix Market (.mtx) 格式的稀疏矩阵，这是 Scanpy 读取最快且最节省内存的方式。
#'
#' @param seurat_obj Seurat 对象。
#' @param output_dir 输出文件夹路径。
#' @param assay 要导出的 Assay 名称 (默认 "RNA" 或 "Spatial")。
#' @param layer 要导出的层 (通常是 "counts" 用于 Cell2Location/原始分析，或 "data" 用于可视化)。
#' @param export_reductions 是否导出 PCA/UMAP 坐标 (默认 TRUE)。
#' @param compress 是否压缩输出文件 (.gz) (默认 TRUE)。
#'
export_seurat_for_scanpy <- function(seurat_obj,
                              output_dir,
                              assay = NULL,
                              layer = "counts",
                              export_reductions = TRUE,
                              compress = TRUE) {
  library(Seurat)
  library(Matrix)
  library(R.utils)

  if (!dir.exists(output_dir)) dir.create(output_dir, recursive = TRUE)
  if (is.null(assay)) assay <- DefaultAssay(seurat_obj)

  message(paste0(">>> 正在导出 Assay: [", assay, "], Layer: [", layer, "]"))

  # 1. 获取矩阵 (处理 V5 Layer)
  assay_matrix <- tryCatch(
    {
      GetAssayData(seurat_obj, assay = assay, layer = layer)
    },
    error = function(e) {
      joined_obj <- JoinLayers(seurat_obj, assay = assay)
      GetAssayData(joined_obj, assay = assay, layer = layer)
    }
  )

  if (!inherits(assay_matrix, "sparseMatrix")) assay_matrix <- as(assay_matrix, "CsparseMatrix")

  # 2. 导出矩阵 (.mtx)
  mtx_path <- file.path(output_dir, "matrix.mtx")
  Matrix::writeMM(assay_matrix, file = mtx_path)

  # 3. 导出 features (关键修复：补齐至 3 列)
  # 第一列: Gene ID, 第二列: Gene Symbol, 第三列: Type
  features_df <- data.frame(
    gene_id = rownames(assay_matrix),
    gene_name = rownames(assay_matrix),
    feature_type = "Gene Expression"
  )
  write.table(features_df,
    file = file.path(output_dir, "features.tsv"),
    row.names = FALSE, col.names = FALSE, sep = "\t", quote = FALSE
  )

  # 4. 导出 barcodes
  write.table(colnames(assay_matrix),
    file = file.path(output_dir, "barcodes.tsv"),
    row.names = FALSE, col.names = FALSE, sep = "\t", quote = FALSE
  )

  # 5. 导出 Metadata
  metadata_df <- seurat_obj@meta.data
  metadata_df$barcode <- rownames(metadata_df)
  metadata_df <- metadata_df[, c("barcode", setdiff(colnames(metadata_df), "barcode"))]
  write.csv(metadata_df, file = file.path(output_dir, "metadata.csv"), row.names = FALSE)

  # 6. 导出降维坐标
  if (export_reductions) {
    for (red in names(seurat_obj@reductions)) {
      reduction_coords <- Embeddings(seurat_obj, reduction = red)
      write.csv(reduction_coords, file = file.path(output_dir, paste0(red, ".csv")), row.names = TRUE)
    }
  }

  # 7. 压缩 (Scanpy 完美支持 .gz)
  if (compress) {
    gzip(file.path(output_dir, "matrix.mtx"), overwrite = TRUE)
    gzip(file.path(output_dir, "features.tsv"), overwrite = TRUE)
    gzip(file.path(output_dir, "barcodes.tsv"), overwrite = TRUE)
  }

  message(paste0("=== 导出完成！适配 Scanpy V3 标准 ==="))
}

exportForScanpy <- export_seurat_for_scanpy

# ==============================================================================
# Spatial Transcriptomics
# ==============================================================================

#' @param spatial_data 空间 Seurat 对象 (单个) 或 Seurat 对象的列表 (list)
#' @param single_cell_data 单细胞参考 Seurat 对象
#' @param cell_type_col (字符串) single_cell_data@meta.data 中包含细胞类型注释的列名
#' @param max_cores (数值) 运行 RCTD 时使用的最大核心数
#' spat <- run_rctd_deconvolution(spatial_data = spalist, single_cell_data = Integrate, cell_type_col = "celltype")

run_rctd_deconvolution <- function(spatial_data,
                          single_cell_data,
                          cell_type_col,
                          max_cores = 8,
                          ...) {
  legacy_args <- map_legacy_args(
    list(...),
    c(
      spadata = "spatial_data",
      scdata = "single_cell_data"
    ),
    "run_rctd_deconvolution"
  )
  if (missing(spatial_data) && !is.null(legacy_args$spatial_data)) spatial_data <- legacy_args$spatial_data
  if (missing(single_cell_data) && !is.null(legacy_args$single_cell_data)) single_cell_data <- legacy_args$single_cell_data

  # Step 1: 加载依赖包
  suppressPackageStartupMessages(library(Seurat))
  suppressPackageStartupMessages(library(spacexr))

  # Step 2: 准备单细胞参考
  message("--- 正在准备 scRNA-seq 参考... ---")

  # 自动处理 Seurat v5 的 JoinLayers 问题
  sc_counts <- tryCatch(
    {
      Seurat::GetAssayData(single_cell_data, assay = "RNA", layer = "counts")
    },
    error = function(e) {
      err_msg <- e$message
      if (grepl("GetAssayData doesn't work for multiple layers in v5 assay", err_msg, ignore.case = TRUE)) {
        message("检测到 Seurat 'counts' layer 未合并。正在自动执行 JoinLayers()...")
        single_cell_data <- JoinLayers(single_cell_data)
        message("...JoinLayers() 完成。正在重新提取 'counts'...")
        return(Seurat::GetAssayData(single_cell_data, assay = "RNA", layer = "counts"))
      } else {
        stop(e)
      }
    }
  )

  # Step 3: 检查参考对象元数据
  if (!cell_type_col %in% colnames(single_cell_data@meta.data)) {
    stop(paste0(
      "错误: '", cell_type_col,
      "' 不是 'single_cell_data@meta.data' 中的有效列名。"
    ))
  }

  cell_types <- single_cell_data@meta.data[[cell_type_col]]
  names(cell_types) <- colnames(single_cell_data)
  cell_types <- as.factor(cell_types)

  if (!"nCount_RNA" %in% colnames(single_cell_data@meta.data)) {
    stop("错误: `single_cell_data@meta.data` 中未找到 `nCount_RNA` 列。请添加或计算。")
  }
  numi_sc <- single_cell_data@meta.data$nCount_RNA
  names(numi_sc) <- colnames(single_cell_data)

  # 创建 Reference 对象
  reference <- spacexr::Reference(sc_counts, cell_types, numi_sc)
  message("--- 参考准备完毕。 ---")


  # =========================================================================
  # 步骤 2: 定义*内部*辅助函数 (Nested Helper Function)
  # (包含所有错误修复)
  # =========================================================================
  run_single_rctd <- function(spatial_obj) {
    message(paste0(
      "... 正在处理 Puck: ",
      ifelse(is.null(spatial_obj@project.name), "N/A", spatial_obj@project.name)
    ))

    # --- 1. 准备 Puck (修复了 assay 和 下标越界 错误) ---

    # 1a. (修复) 首先获取坐标，这是“在组织上” spots 的“标准名单”
    tissue_coords <- Seurat::GetTissueCoordinates(spatial_obj)
    in_tissue_barcodes <- rownames(tissue_coords)

    # 1b. (!!! 关键修复 !!!) 明确指定 assay = "Spatial"
    spatial_counts <- tryCatch(
      # 尝试 v5 格式
      Seurat::GetAssayData(spatial_obj, assay = "Spatial", layer = "counts"),
      error = function(e) {
        # 如果失败 (v3/v4), 尝试 v3/v4 格式
        Seurat::GetAssayData(spatial_obj, assay = "Spatial", slot = "counts")
      }
    )

    # (安全检查)
    if (nrow(spatial_counts) == 0) {
      stop(paste0("在样本 ", spatial_obj@project.name, " 的 'Spatial' assay 中未找到 'counts'。"))
    }

    # 1c. (修复) 过滤 counts 矩阵，使其只包含“在组织上”的 barcodes
    final_barcodes <- intersect(in_tissue_barcodes, colnames(spatial_counts))

    filtered_spatial_counts <- spatial_counts[, final_barcodes, drop = FALSE]
    filtered_tissue_coords <- tissue_coords[final_barcodes, , drop = FALSE]

    # (安全检查) 如果过滤后没有 spots
    if (length(final_barcodes) == 0) {
      message(paste0("警告: 样本 ", spatial_obj@project.name, " 在过滤后没有 'in tissue' spots。返回原始对象。"))

      # 返回一个空的、但结构正确的元数据框，以避免 AddMetaData 失败
      all_spatial_barcodes <- Seurat::Cells(spatial_obj)
      aligned_metadata <- data.frame(row.names = all_spatial_barcodes)

      # 获取预期的细胞类型列名
      expected_cols <- make.names(levels(reference@cell_types))
      for (col in expected_cols) {
        aligned_metadata[[col]] <- NA
      }
      aligned_metadata$"first.type" <- NA

      return(aligned_metadata)
    }

    # 1d. (修复) 从“过滤后的” counts 矩阵计算 nUMI
    filtered_spatial_numi <- colSums(filtered_spatial_counts)

    # 1e. (修复) 现在三者 100% 匹配
    spatial_rna <- spacexr::SpatialRNA(filtered_tissue_coords, filtered_spatial_counts, filtered_spatial_numi)


    # --- 2. 运行 RCTD ---
    rctd_result <- spacexr::create.RCTD(spatial_rna, reference, max_cores = max_cores)
    rctd_result <- spacexr::run.RCTD(rctd_result, doublet_mode = "full")

    # --- 3. (关键修改) 提取完整的“丰度”矩阵 ---
    weights_df <- as.data.frame(rctd_result@results$weights, stringsAsFactors = FALSE)

    # 4. 清理列名 (例如 "B cell" -> "B.cell")
    colnames(weights_df) <- make.names(colnames(weights_df))

    # --- 4b. (!!! 新增代码 !!!) 计算 first.type ---
    # 检查以确保 md_raw 不是空的 (例如，如果 RCTD 失败或只有1个 spot)
    if (nrow(weights_df) > 0 && ncol(weights_df) > 0) {
      max_col_indices <- apply(weights_df, 1, which.max)

      # 使用索引从列名中提取细胞类型
      weights_df$"first.type" <- colnames(weights_df)[max_col_indices]
    } else {
      # 如果 md_raw 为空, 创建一个空的 'first.type' 列以防后续步骤出错
      weights_df$"first.type" <- character(0)
    }
    # --- 新增代码结束 ---


    # --- 5. (关键修复) 稳健地对齐元数据 ---

    # 5a. 获取原始 Seurat 对象中的所有 barcodes
    all_spatial_barcodes <- Seurat::Cells(spatial_obj)

    # 5b. 获取 RCTD 成功处理过的 barcodes
    rctd_processed_barcodes <- rownames(weights_df)

    # 5c. 创建一个“安全”的新数据框，它 100% 匹配 Seurat 对象 (预填充 NA)
    aligned_metadata <- data.frame(row.names = all_spatial_barcodes)

    # 5d. 遍历所有 RCTD 计算出的细胞类型列 (现在会自动包含 'first.type')
    for (col_name in colnames(weights_df)) {
      aligned_metadata[[col_name]] <- NA
      # ...然后，只在“RCTD处理过的”spots上填充真实比例 (或 first.type)
      aligned_metadata[rctd_processed_barcodes, col_name] <- weights_df[rctd_processed_barcodes, col_name]
    }

    # --- 6. 返回这个“安全对齐”后的元数据 ---
    return(aligned_metadata)
  }
  # =========================================================================
  # 内部辅助函数定义结束
  # =========================================================================

  # --- 步骤 3: 自动检测模式并*调用*内部函数 ---

  if (methods::is(spatial_data, "Seurat")) {
    message(paste0("--- 检测到单个 Seurat 对象。正在运行 RCTD... ---"))

    rctd_metadata <- run_single_rctd(spatial_data)

    spatial_data_out <- Seurat::AddMetaData(spatial_data, metadata = rctd_metadata)
    message("--- RCTD (单个) 完成。---")
    return(spatial_data_out)
  } else if (is.list(spatial_data)) {
    message(paste0("--- 检测到 Seurat 对象列表。正在循环运行 RCTD... ---"))

    spatial_data_out_list <- base::lapply(names(spatial_data), function(sample_name) {
      spatial_obj <- spatial_data[[sample_name]]
      message(paste0("\n--- --------------------------------- ---"))
      message(paste0("--- 正在处理列表中的: '", sample_name, "' ---"))

      rctd_metadata <- run_single_rctd(spatial_obj)

      spatial_obj_out <- Seurat::AddMetaData(spatial_obj, metadata = rctd_metadata)
      return(spatial_obj_out)
    })

    names(spatial_data_out_list) <- names(spatial_data)
    message("\n--- RCTD (列表) 全部完成。---")
    return(spatial_data_out_list)
  } else {
    stop("错误: `spatial_data` 既不是单个 Seurat 对象，也不是 Seurat 对象的列表。")
  }
}

RCTD_pipeline <- run_rctd_deconvolution



#' @title 批量绘制 RCTD 细胞丰度的空间热图
#'
#' @description
#' 遍历一个 Seurat 对象列表 (spalist)，并为 run_rctd_deconvolution 函数
#' 计算出的每一种细胞丰度（比例）绘制并保存一张 SpatialFeaturePlot。
#'
#' @param seurat_list (list) 一个包含多个 Seurat 对象的列表 (例如 spalist)。
#' @param sc_ref_obj (Seurat) 您用于 RCTD 的单细胞参考对象 (例如 Integrate)。
#' @param cell_type_col (string) 在 sc_ref_obj@meta.data 中包含
#'   细胞类型注释的列名 (例如 "celltype")。
#' @param output_dir (string) 用于保存所有 PNG 图片的文件夹路径。
#' @param pt_size_factor (numeric) SpatialFeaturePlot 的点大小。
#'   1.6 是 Visium 较好的默认值。
#' @param plot_width (numeric) ggsave 保存的图片宽度。
#' @param plot_height (numeric) ggsave 保存的图片高度。
#' @param plot_dpi (numeric) ggsave 保存的图片分辨率。
#'
#' @return NULL (此函数仅用于保存图片到硬盘)
#'
batch_save_rctd_plots <- function(seurat_list,
                            sc_ref_obj,
                            cell_type_col,
                            output_dir = "./RCTD_Spatial_Plots",
                            pt_size_factor = 2.5,
                            plot_width = 8,
                            plot_height = 6,
                            plot_dpi = 300) {
  # --- 1. (新) 沉默化加载依赖包 ---
  suppressPackageStartupMessages(library(Seurat))
  suppressPackageStartupMessages(library(ggplot2))
  suppressPackageStartupMessages(library(dplyr))

  # --- 2. 准备工作 ---

  # 创建输出目录
  dir.create(output_dir, showWarnings = FALSE)

  # 3. (关键) 自动从您的 sc_ref_obj (Integrate) 对象中获取细胞类型列表

  # 3a. 检查列名是否存在
  if (!cell_type_col %in% colnames(sc_ref_obj@meta.data)) {
    stop(paste0("错误: '", cell_type_col, "' 不是 sc_ref_obj@meta.data 中的有效列名。"))
  }

  # 3b. 提取原始细胞类型名称
  original_cell_types <- levels(as.factor(sc_ref_obj@meta.data[[cell_type_col]]))

  # 3c. (重要!) 将它们转换为 Seurat meta.data 中兼容的列名
  #     (这必须与 run_rctd_deconvolution 内部的 make.names() 步骤一致)
  #     (例如 "Proliferative B cell" -> "Proliferative.B.cell")
  cell_type_columns_to_plot <- make.names(original_cell_types)

  message(paste0("--- 开始批量绘图 ---"))
  message(paste0("总样本数: ", length(names(seurat_list))))
  message(paste0("总细胞类型数: ", length(cell_type_columns_to_plot)))
  message(paste0("输出目录: ", output_dir))

  # --- 4. 嵌套循环 (Nested Loop) ---

  # 外层循环：遍历每个样本 (YFZ1, ZYLBJ1, ...)
  for (sample_name in names(seurat_list)) {
    spatial_obj <- seurat_list[[sample_name]]

    message(paste0("... 正在处理样本: ", sample_name))

    # 内层循环：遍历每种细胞类型 (B.cell, T.cell, Mesothelial.cells ...)
    for (cell_type in cell_type_columns_to_plot) {
      # (安全检查) 检查这个细胞类型列是否存在于 meta.data 中
      if (!cell_type %in% colnames(spatial_obj@meta.data)) {
        warning(paste0("在样本 ", sample_name, " 中未找到列: ", cell_type, "。跳过。"))
        next # 跳到下一个细胞类型
      }

      # 1. 创建绘图对象
      plot_obj <- Seurat::SpatialFeaturePlot(
        spatial_obj,
        features = cell_type,
        pt.size.factor = pt_size_factor
      )
      # 2. 定义文件名 (例如: "YFZ1_Proliferative.B.cell.png")
      file_path <- file.path(output_dir, paste0(sample_name, "_", cell_type, ".pdf"))

      # 3. 保存图片
      ggplot2::ggsave(
        file_path,
        plot = plot_obj,
        width = plot_width,
        height = plot_height,
        dpi = plot_dpi
      )
    } # 内层循环结束
  } # 外层循环结束

  message("--- 所有绘图已完成。---")
}

# ==============================================================================
# Backward-Compatible Aliases
# ==============================================================================
color_palette_npg_20 <- palette_npg_20
color_palette_muted_20 <- palette_muted_20
color_palette_vivid_20 <- palette_vivid_20
color_palette_retro_20 <- palette_retro_20
color_palette_classic <- palette_classic
color_palette_elegant <- palette_elegant
color_palette_vibrant <- palette_vibrant
color_palette_deep <- palette_deep
color_palette_scientific_balanced <- palette_scientific_balanced
color_palette_scientific_deep <- palette_scientific_deep

setup_arial_font <- register_arial_font
normalize_legacy_args <- map_legacy_args
run_go_enrichment <- enrich_go_terms
run_kegg_enrichment_direct <- enrich_kegg_terms
run_enrichment_direct <- enrich_terms
ultimate_seurat <- run_seurat_workflow
ultimate_recluster <- recluster_seurat_subset
theme_scp_minimal <- theme_sc_minimal
ultimate_dotplot_v4 <- plot_dotplot
ultimate_sankey <- plot_cell_type_sankey
ultimate_umap <- plot_dimensional_reduction
ultimate_dotplot <- plot_dotplot_basic
ultimate_difference <- run_pairwise_de_by_celltype
run_all_cell_types_de <- run_de_for_all_cell_types
run_cellchat_comparison_pipeline <- run_cellchat_comparison
run_full_cellchat_workflow <- run_cellchat_workflow
get_cell_specific_changes <- get_cellchat_changes_by_celltype
cellchat_changes <- summarize_cellchat_changes
quick_enrich_all <- run_batch_enrichment
generate_enrichment_all <- generate_batch_enrichment_reports
plot_cluster_enrichment_heatmap_v2 <- plot_cluster_enrichment_heatmap
export_for_scanpy <- export_seurat_for_scanpy
rctd_pipeline <- run_rctd_deconvolution
batch_plot_rctd <- batch_save_rctd_plots
