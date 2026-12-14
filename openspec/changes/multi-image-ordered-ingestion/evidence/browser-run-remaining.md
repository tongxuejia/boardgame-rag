create game 浏览器验证组: 游戏《浏览器验证组》已创建，现在可以上传资料。
alias-create: 《浏览器验证组》的规则已入库（校验和 6b9a48966ed1…）。现在可以在下方提问。
screenshot browser-17-alias-create.png
create game 别名源游戏: 游戏《别名源游戏》已创建，现在可以上传资料。
alias-hit: 已有游戏《别名源游戏》，已关联到它。
screenshot browser-18-alias-hit.png
content-conflict: 共 2 张图片；按文件名排序；页序：1·c1.png → 2·c2.png；内容页码冲突，已按文件名排序
screenshot browser-10-content-conflict.png
filename-mismatch: 共 2 张图片；按内容页码排序；页序：2·page3.png → 1·page1.png；文件名顺序与内容页码不一致，以内容页码为准
screenshot browser-11-filename-mismatch.png
precheck-timeout: 共 2 张图片；按文件名排序；页序：1·cover.jpg → 2·back.jpg；页序预检未完成（timeout）
screenshot browser-12-precheck-timeout.png
precheck-partial: 共 2 张图片；按文件名排序；页序：1·cover.jpg → 2·back.jpg；部分页面未读到页码，页序可能不准确
screenshot browser-13-precheck-partial.png
create game 失效验证游戏: 游戏《失效验证游戏》已创建，现在可以上传资料。
deleted game a24bc1e12cfd430ab01a351c05928547 from sqlite
game-gone: 原游戏已不存在，请取消后重新选择游戏。（GAME_NOT_FOUND）
screenshot browser-14-game-gone.png
merge-failed: 合并 PDF 失败（UPLOAD_FAILED）
screenshot browser-15-merge-failed.png
rejected: 文件内容与扩展名不匹配：corrupt.jpg（INVALID_FILE_TYPE）
screenshot browser-16-rejected.png
create game 失败验证游戏: 游戏《失败验证游戏》已创建，现在可以上传资料。
task-failed: 未能从资料中识别出有效文本。（OCR_FAILED）
screenshot browser-19-task-failed.png
DONE

注：脚本最初等待的错误码是 `EXTRACT_FAILED`，实际流水线在文本提取阶段返回 `OCR_FAILED`；页面同样展示「处理失败」与错误码，场景通过。