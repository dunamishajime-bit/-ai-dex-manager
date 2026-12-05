import test from 'node:test';import assert from 'node:assert/strict';
import {parseVenueJson} from '../lib/aster-venue-json';
test('unsafe venue IDs remain exact decimal strings',()=>{
 const x=parseVenueJson('{"id":90071992547409931234,"orderId":9007199254740993,"small":123,"qty":0.001,"largeDecimal":1234567890123456.5,"exp":1.2345678901234567e20}') as any;
 assert.equal(x.id,'90071992547409931234');assert.equal(x.orderId,'9007199254740993');assert.equal(x.small,123);assert.equal(x.qty,.001);assert.equal(x.largeDecimal,1234567890123456.5);assert.equal(typeof x.exp,'number');
});
test('quoted digits, negative integers and invalid JSON retain safe behavior',()=>{
 const x=parseVenueJson('{"text":"id 90071992547409931234 \\"quote\\"", "n":-90071992547409931234,"safe":9007199254740991}') as any;
 assert.equal(x.text,'id 90071992547409931234 "quote"');assert.equal(x.n,'-90071992547409931234');assert.equal(typeof x.safe,'number');
 assert.equal(parseVenueJson('not-json'),'not-json');assert.equal(parseVenueJson(''),null);
});
