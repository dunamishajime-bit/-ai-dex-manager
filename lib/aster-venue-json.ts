/**
 * Preserve integer venue IDs outside JavaScript's safe range before JSON.parse.
 * Strings and fractional/exponent numbers keep normal JSON semantics.
 */
export function parseVenueJson(text:string):unknown {
 if(!text)return null;
 try {
  const protectedJson=text.replace(/"(?:\\.|[^"\\])*"|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?/g,token=>{
   if(token.startsWith('"')||/[.eE]/.test(token))return token;
   const n=BigInt(token);
   return n>BigInt(Number.MAX_SAFE_INTEGER)||n<BigInt(Number.MIN_SAFE_INTEGER)?JSON.stringify(token):token;
  });
  return JSON.parse(protectedJson) as unknown;
 } catch { return text; }
}
