# OutlookRegister  

Outlook 注册机  
选择器经常更新，不保证时效性，自行测试。 

- 模拟人类填表操作  
- 自动过验证码  
- 注册成功  

设置相关：  
1.playwright使用性较差,如果使用playwright，则需要自行寻找指纹浏览器并填写绝对路径。  
2.如果使用patchright,且不需要Oauth2，则只需要更改代理地址.  
3.`Bot_protection_wait`单位为秒。  
4.`client_id`与`redirect_url`可以前往[Azure](https://azure.microsoft.com/zh-cn?OCID=cmmyhidqdn5_brandzone__EFID__)注册获取，不需要Oauth2可留空。  
5.`client_id`与`redirect_url`格式通常类似于`xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx`和`http://localhost:8000`。  
5.1 若换 Token 报 `AADSTS70002` 需要 `client_secret`：在 Azure「证书和密码」新建客户端密码，填到 `config.json` 的 `oauth2.client_secret`。  
6.`Scopes`按照申请的权限填，不需要Oauth2可留空。  

使用教程：  
1.使用本地代理IP**搭建代理池**，在`config.json`填写你的代理地址。  
2.在设置中调整并发与最大注册量。  
3.如果你需要Oauth2，请在`config.json`中修改`"enable_oauth2"`的值为`true`并填写`Scopes`、`client_id`与`redirect_url`。  
4.安装相关依赖`pip install -r requirements.txt`，如果未安装相关浏览器，使用`patchright install chromium`。  
5.视运行脚本填写或留空`browser_path`。  
6.`python main.py`。  

注意事项：  
**IP**与成功率高度正相关，同一IP短时间不宜多次注册。
邮箱自动存储到工作目录的`Results`下。  

---

## 项目注册（自有项目）

用已生成的 Outlook 邮箱（需 OAuth2 Token）自动注册你自己的项目。仅用于自有项目测试。

### 前置条件
1. 先跑通 Outlook 注册：`python main.py`，并开启 `oauth2.enable_oauth2`，生成 `Results/outlook_token.txt`
2. 在 `config.json` → `project_register.register_url` **自行填写**目标注册页完整 URL
3. 按实际页面调整 `project_register.selectors`（默认已按常见字段写好：姓/名/邮箱/密码/Turnstile/OTP）

### 帐号密码换 Token
若只有 `logged_email.txt` / `unlogged_email.txt`（邮箱: 密码），没有 `outlook_token.txt`：
```bash
python password_to_token.py
```
会打开浏览器走 OAuth（自动填帐号密码），成功后追加写入 `Results/outlook_token.txt`。  
前提：Azure 应用已支持个人 Microsoft 帐户，且 `client_id` / `redirect_url` 配置正确。

### 运行
```bash
# 项目注册流程
python project_register.py

# 只拉取某邮箱验证码（不跑注册）
python project_register.py --otp you@outlook.com
```

### 结果文件
- 成功：`Results/project_registered.txt`（邮箱---Outlook密码---项目密码）
- 失败：`Results/project_register_failed.txt`（邮箱---步骤---原因---URL）
- 已写入上述文件的邮箱不会重复取用

### 流程说明
默认 `flow`：填写资料 → 继续 → 真人验证（`#cf-turnstile` iframe 内勾选）→ 使用邮箱验证码继续 → 设密码 → 继续 → 再真人验证 → 拉取并填写邮箱验证码 → 手机号步骤跳过（`phone.enabled=false`）

### 调参提示
- 验证码识别：改 `project_register.otp.body_regex` / `subject_keywords` / `from_keywords`
- 真人验证失败：检查 Turnstile 是否仍为可点击 checkbox；复杂挑战本期不保证
- 手机号接码：等接码平台就绪后再把 `phone.enabled` 设为 `true` 并实现接码逻辑

### 手工验收清单
- [ ] 缺 `register_url` 时脚本拒绝启动
- [ ] 无可用 Token 邮箱时明确报错
- [ ] 姓/名/邮箱/密码自动填写
- [ ] 两次「请验证您是真人」自动点击
- [ ] 邮箱验证码自动获取并填入 6 格 OTP
- [ ] 手机号步骤被跳过
- [ ] 成功/失败分别写入独立 Results 文件

