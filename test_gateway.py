import json, threading, unittest
from http.client import HTTPConnection
from unittest.mock import patch
import gateway, policy


class Test(unittest.TestCase):
    def test_policy(self):
        self.assertEqual(policy.score("zebra"), .5)
        self.assertEqual(policy.benchmark()['correct'], 18)
        self.assertEqual(policy.route('Design distributed systems'), 'deep')
        self.assertEqual(policy.route('Translate to English'), 'fast')

    def test_http(self):
        server = gateway.ThreadingHTTPServer(('127.0.0.1',0),gateway.Handler)
        threading.Thread(target=server.serve_forever,daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        def send(data,path='/route'):
            c=HTTPConnection(*server.server_address,timeout=3)
            c.request('POST',path,json.dumps(data),{'Content-Type':'application/json'})
            r=c.getresponse()
            return r.status,json.loads(r.read())
        self.assertEqual(send({})[0],400)
        self.assertEqual(send('x'*66000)[0],413)
        request={'messages':[{'role':'user','content':'Translate to English'}]}
        self.assertEqual(send(request)[1]['tier'],'fast')
        path='/v1/chat/completions'
        with patch.dict('os.environ',clear=True):
            self.assertEqual(send(request,path)[0],503)
        with patch('gateway.complete',return_value=(200,{'choices':['test']})) as mock:
            self.assertEqual(send(request,path)[0],200)
            mock.assert_called_once_with(request['messages'],'fast')
