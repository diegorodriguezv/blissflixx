var Utils = {
  rpc: function(module, fn, data, cb) {
    var url = '/api/' +  module
    var payload = { fn: fn }
    if (data) payload['data'] = JSON.stringify(data)
    // Bounded. A server that has accepted the connection and then stopped
    // answering used to leave the page spinning for ever; allow enough time for
    // slower operations (e.g. subtitle search) while still failing eventually.
    $.ajax({
      url: url,
      data: payload,
      dataType: 'json',
      timeout: 120000,
      success: function(data) {
        cb(null, data)
      },
      error: function(xhr, textStatus) {
        if (textStatus === 'timeout') {
          return cb(Utils.createError('timeout', 'The server did not answer'))
        }
        var msg = ''
        if (xhr.status === 0) {
          return cb(Utils.createError('offline','offline'))
        }
        else if ((xhr.responseText || '').lastIndexOf('{', 0) === 0) {
          obj = JSON.parse(xhr.responseText)
          msg = obj.error
        } else {
          msg = xhr.responseText || textStatus
        }
        cb(Utils.createError(textStatus + ": " + xhr.status, msg))
      }
    })
  },
isOffline: function(err) {
    /*
     * Whether this is the "could not reach the server" error rather than the
     * server saying no.
     *
     * rpc() builds two different things and neither says which it is. A
     * rejected request with a body is the server's answer, and it must be shown.
     * A failed connection has no body and is reported as '/offline/offline',
     * which is not a fault in the server and is not something the person
     * pressing the button can do anything about.
     *
     * The one place that matters is reboot and shutdown: the machine is asked
     * to go down and then the reply never arrives, because the machine went
     * down. Treating that as a failure would put an error page in front of
     * someone whose button worked.
     */
    return typeof err === 'string' && err.indexOf('/offline/') === 0
  },
  /*
   * A short confirmation, shown by the application shell for a few seconds.
   *
   * It exists for actions that navigate: saving the channel settings goes back
   * to the list, so the page that did the saving is not there to say "Saved."
   */
  flash: function(message, ms) {
    if (typeof RiotControl !== 'undefined') {
      RiotControl.trigger('se_flash', message, ms || 3000)
    }
  },
  goRoute: function() {
    var route = arguments[0]
    for (i=1; i<arguments.length; i++) {
      route += '/' + encodeURIComponent(arguments[i])
    }
    riot.route(route)
  },
  createError: function(type, msg) {
    return '/' + encodeURIComponent(type) + '/' + encodeURIComponent(msg)
  },
  /*
   * The words to put on screen for an error built by createError().
   *
   * One parser for both places that show an error: the full error page and the
   * subtitle search, which shows its failure in the page so the fields and the
   * Retry button stay. They used to have their own copies and had already
   * drifted -- the subtitle one did not know 404 -- so the same server answer
   * could be titled differently depending on where it arrived.
   */
  errorParts: function(err) {
    if (typeof err !== 'string') {
      return {
        title: 'Something went wrong',
        summary: 'An unexpected error occurred.',
        details: '',
        offline: false
      }
    }
    var parts = err.split('/')
    var type = decodeURIComponent(parts[1] || '')
    var msg = decodeURIComponent(parts.slice(2).join('/') || '')
    var offline = type === 'offline'
    var statusMatch = type.match(/:\s*(\d{3})$/)
    var status = statusMatch ? statusMatch[1] : null
    var title = 'Something went wrong'
    if (offline) {
      title = 'It looks like the server is not running.'
    } else if (type.indexOf('timeout') === 0) {
      title = 'Request timed out'
    } else if (status === '400') {
      title = 'Could not complete request'
    } else if (status === '404') {
      title = 'Not found'
    } else if (status === '503') {
      title = 'Service unavailable'
    } else if (status === '500') {
      title = 'Something went wrong'
    } else if (status) {
      title = 'Request failed (' + status + ')'
    } else if (type) {
      title = type
    }
    var text = (msg || '').replace(/\s+$/, '') || 'An unexpected error occurred.'
    var lines = text.split('\n')
    var looksTrace = text.indexOf('Traceback') >= 0 || text.indexOf('  File ') >= 0 || lines.length > 4
    return {
      title: title,
      summary: looksTrace ? lines[0] : text,
      details: looksTrace ? text : '',
      offline: offline
    }
  },
  showError: function(err) {
    // While the machine is rebooting or shutting down, the server being
    // unreachable is the state that was asked for, not a fault in it.
    //
    // Something polls the server every second and something routes here when a
    // poll fails, so the moment the machine goes down -- which for a reboot is
    // a second after the button -- the whole page is replaced by:
    //
    //   It looks like the server is not running. Please restart the server
    //   and try again.
    //
    // On the screen of someone who just asked it to reboot, telling them to
    // restart the thing they are already restarting, and burying the bar that
    // says what is actually happening underneath a page about a fault that
    // does not exist.
    //
    // So this says nothing while a power action is in flight. The bar at the
    // bottom already covers it, and the error is still there to come back to
    // for any request that genuinely failed.
    //
    // Either way of knowing that, because this tab may not be the one that
    // pressed the button. The machine is announced in every status poll, so a
    // tab that only watched is told as well -- and without that half, a click
    // here during a reboot asked for in the tab beside it replaced the page
    // with "please restart the server" while the server was rebooting because
    // somebody had asked it to.
    //
    // Read from the server's own answer, because the server is the only thing
    // that knows about a press made anywhere but this tab, and because it is
    // also what knows the difference between a message that is a fault and one
    // that is the machine leaving.
    if (typeof powerStore !== 'undefined' && powerStore.getMsg()) return
    if (typeof playerStore !== 'undefined' && playerStore.getStatus().Restart) return
    riot.route('error' + err)
  },
  decodeURI: function(val) {
    val = decodeURIComponent(val)
    if (val === 'undefined') val = ''
    return val
  },
}
