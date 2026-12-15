% a product accumulated in a loop from an integer start (x = 1; ... x = x * k) is a double, as in Octave: no 32-bit overflow
function xprodreal()
  for n = [10 20 30]
    fprintf('%.10g\n', cheb(n));
  end
  f = 1;
  for k = 1:15
    f = k * f;
  end
  fprintf('%.17g\n', f);
  p = 1; q = 1;
  for k = 1:40
    p *= 3;
  end
  fprintf('%.17g\n', p);
end
function exact = cheb(expon)
  top = 1;
  bot = 1;
  for i = 2:2:expon
    top = top * (i - 1);
    bot = bot * i;
  end
  exact = pi * top / bot;
end
