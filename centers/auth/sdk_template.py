"""
前端 Auth SDK 模板 — 生成 sdk.js
"""
_AUTH_SDK_JS = """
// ===== 运营系统鉴权 SDK =====
(function() {
  'use strict';

  var AUTH_TOKEN_KEY = 'auth_token';

  function getToken() {
    return localStorage.getItem(AUTH_TOKEN_KEY);
  }

  function setToken(token) {
    if (token) {
      localStorage.setItem(AUTH_TOKEN_KEY, token);
      // 同时写入 cookie (HTTP-only 不适合纯前端，这里后端也支持 header token)
      document.cookie = 'auth_token=' + token + ';path=/;max-age=86400';
    } else {
      localStorage.removeItem(AUTH_TOKEN_KEY);
    }
  }

  function currentUser() {
    try {
      return JSON.parse(localStorage.getItem('auth_user') || 'null');
    } catch(e) { return null; }
  }

  function setUser(user) {
    if (user) {
      localStorage.setItem('auth_user', JSON.stringify(user));
    } else {
      localStorage.removeItem('auth_user');
    }
  }

  function isAdmin() {
    var u = currentUser();
    return u && u.role === 'admin';
  }

  function isImpersonating() {
    var u = currentUser();
    return u && u.impersonating;
  }

  window.Auth = {
    getToken: getToken,
    currentUser: currentUser,
    isAdmin: isAdmin,
    isImpersonating: isImpersonating,

    login: function(username, password) {
      return fetch('/api/auth/login', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({username: username, password: password})
      }).then(function(r) { return r.json(); }).then(function(data) {
        if (data.success && data.token) {
          setToken(data.token);
          return Auth.checkSession();
        }
        throw new Error(data.error || '登录失败');
      });
    },

    logout: function() {
      localStorage.removeItem(AUTH_TOKEN_KEY);
      localStorage.removeItem('auth_user');
      document.cookie = 'auth_token=;path=/;max-age=0';
      window.location.href = '/login.html';
    },

    checkSession: function() {
      return fetch('/api/auth/check', {
        headers: {'Authorization': 'Bearer ' + getToken()}
      }).then(function(r) {
        if (r.status === 401) {
          setUser(null);
          return null;
        }
        return r.json();
      }).then(function(data) {
        if (data && data.success && data.user) {
          setUser(data.user);
          return data.user;
        }
        setUser(null);
        return null;
      }).catch(function() {
        setUser(null);
        return null;
      });
    },

    requireLogin: function() {
      if (!getToken()) {
        var path = window.location.pathname + window.location.search;
        window.location.href = '/login.html?redirect=' + encodeURIComponent(path);
        return false;
      }
      // 异步检查 session（不阻塞页面加载）
      Auth.checkSession().then(function(user) {
        if (!user) {
          var path = window.location.pathname + window.location.search;
          window.location.href = '/login.html?redirect=' + encodeURIComponent(path);
        }
      });
      return true;
    },

    fetch: function(url, options) {
      options = options || {};
      options.headers = options.headers || {};
      var token = getToken();
      if (token) {
        options.headers['Authorization'] = 'Bearer ' + token;
      }
      return fetch(url, options).then(function(resp) {
        if (resp.status === 401) {
          // 未授权 → 跳转登录
          Auth.logout();
          throw new Error('未授权，请重新登录');
        }
        return resp;
      });
    },

    // admin 切换身份
    showImpersonateDialog: function() {
      var target = prompt('输入要切换的用户名：');
      if (target && target.trim()) {
        Auth.impersonate(target.trim());
      }
    },

    impersonate: function(targetUsername) {
      return fetch('/api/auth/impersonate/' + encodeURIComponent(targetUsername), {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'Authorization': 'Bearer ' + getToken()
        }
      }).then(function(r) { return r.json(); }).then(function(data) {
        if (data.success && data.token) {
          setToken(data.token);
          window.location.reload();
        } else {
          alert('切换失败: ' + (data.error || '未知错误'));
        }
      }).catch(function(e) {
        alert('切换失败: ' + e.message);
      });
    },

    changePassword: function(oldPassword, newPassword) {
      return fetch('/api/auth/change-password', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'Authorization': 'Bearer ' + getToken()
        },
        body: JSON.stringify({old_password: oldPassword, new_password: newPassword})
      }).then(function(r) { return r.json(); });
    },

    showChangePasswordDialog: function() {
      var overlay = document.createElement('div');
      overlay.style.cssText = 'position:fixed;top:0;left:0;right:0;bottom:0;background:rgba(0,0,0,0.35);z-index:99999;display:flex;align-items:center;justify-content:center;';
      overlay.innerHTML = '<div style="background:#fff;border-radius:12px;padding:28px 24px;width:380px;max-width:90vw;box-shadow:0 4px 24px rgba(0,0,0,0.15);">' +
        '<h2 style="font-size:16px;margin:0 0 4px;">✒️ 修改密码</h2>' +
        '<p style="color:#888;font-size:12px;margin-bottom:16px;">输入当前密码和新密码</p>' +
        '<div class="pwd-form-group" style="margin-bottom:10px;">' +
        '  <label style="display:block;font-size:12px;color:#555;margin-bottom:3px;">当前密码</label>' +
        '  <input type="password" id="pwd-old" style="width:100%;padding:8px 10px;border:1px solid #d9d9d9;border-radius:6px;font-size:13px;outline:none;box-sizing:border-box;" placeholder="输入当前密码">' +
        '</div>' +
        '<div class="pwd-form-group" style="margin-bottom:10px;">' +
        '  <label style="display:block;font-size:12px;color:#555;margin-bottom:3px;">新密码</label>' +
        '  <input type="password" id="pwd-new" style="width:100%;padding:8px 10px;border:1px solid #d9d9d9;border-radius:6px;font-size:13px;outline:none;box-sizing:border-box;" placeholder="至少4位">' +
        '</div>' +
        '<div class="pwd-form-group" style="margin-bottom:10px;">' +
        '  <label style="display:block;font-size:12px;color:#555;margin-bottom:3px;">确认新密码</label>' +
        '  <input type="password" id="pwd-confirm" style="width:100%;padding:8px 10px;border:1px solid #d9d9d9;border-radius:6px;font-size:13px;outline:none;box-sizing:border-box;" placeholder="再次输入新密码">' +
        '</div>' +
        '<div id="pwd-error" style="color:#e53935;font-size:12px;margin-bottom:6px;display:none;"></div>' +
        '<div style="display:flex;gap:8px;justify-content:flex-end;margin-top:12px;">' +
        '  <button id="pwd-cancel" style="padding:8px 16px;border:1px solid #d9d9d9;border-radius:6px;background:#fff;cursor:pointer;font-size:13px;">取消</button>' +
        '  <button id="pwd-save" style="padding:8px 16px;border:none;border-radius:6px;background:#1a1a2e;color:#fff;cursor:pointer;font-size:13px;">保存密码</button>' +
        '</div></div>';
      document.body.appendChild(overlay);

      var oldInp = overlay.querySelector('#pwd-old');
      var newInp = overlay.querySelector('#pwd-new');
      var confInp = overlay.querySelector('#pwd-confirm');
      var errEl = overlay.querySelector('#pwd-error');

      function doSave() {
        var oldVal = oldInp.value;
        var newVal = newInp.value;
        var confVal = confInp.value;
        if (!oldVal || !newVal) { errEl.textContent = '请填写完整'; errEl.style.display='block'; return; }
        if (newVal.length < 4) { errEl.textContent = '新密码至少4位'; errEl.style.display='block'; return; }
        if (newVal !== confVal) { errEl.textContent = '两次新密码不一致'; errEl.style.display='block'; return; }
        errEl.style.display = 'none';
        document.getElementById('pwd-save').disabled = true;
        document.getElementById('pwd-save').textContent = '保存中...';
        Auth.changePassword(oldVal, newVal).then(function(data) {
          if (data.success) {
            overlay.remove();
            Auth.logout();
          } else {
            errEl.textContent = data.error || '修改失败';
            errEl.style.display = 'block';
            document.getElementById('pwd-save').disabled = false;
            document.getElementById('pwd-save').textContent = '保存密码';
          }
        }).catch(function(e) {
          errEl.textContent = '网络错误'; errEl.style.display='block';
          document.getElementById('pwd-save').disabled = false;
          document.getElementById('pwd-save').textContent = '保存密码';
        });
      }

      overlay.querySelector('#pwd-cancel').onclick = function() { overlay.remove(); };
      overlay.querySelector('#pwd-save').onclick = doSave;
      overlay.onclick = function(e) { if (e.target === overlay) overlay.remove(); };
      [oldInp, newInp, confInp].forEach(function(el) {
        el.addEventListener('keydown', function(e) { if (e.key === 'Enter') doSave(); });
      });
      oldInp.focus();
    },

    stopImpersonate: function() {
      fetch('/api/auth/impersonate/stop', {
        method: 'POST',
        headers: {'Authorization': 'Bearer ' + getToken()}
      }).then(function() {
        // 重新登录获取纯净 token
        return Auth.checkSession();
      }).then(function() {
        document.cookie = 'auth_token=;path=/;max-age=0';
        localStorage.removeItem(AUTH_TOKEN_KEY);
        localStorage.removeItem('auth_user');
        window.location.href = '/login.html?re=stop';
      });
    }
  };

  // 页面加载时检查登录状态
  if (getToken()) {
    Auth.checkSession();
  }
})();
"""


def get_sdk_js() -> str:
    return _AUTH_SDK_JS.strip() + "\n"
