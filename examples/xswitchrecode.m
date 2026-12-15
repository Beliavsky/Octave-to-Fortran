% switch x with every case (and otherwise) replacing x, a string option made a number: the x before the switch has its own name and type
function xswitchrecode()
  show(3, 'ascii'); show(4, 'Binary'); show(5, 'BIG');
end
function show(n, fmt)
  fprintf('%s: ', fmt);
  switch lower(fmt)
    case 'ascii'
      fmt = 0;
    case {'binary', 'big'}
      fmt = n;
    otherwise
      error('unknown format %s', fmt);
  end
  fprintf('%d\n', fmt + 1);
end
