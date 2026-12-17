% handles chosen at run time that capture variables of their host; a real value that
% becomes complex (sqrt of a negative, where the code takes imag); functions F and f;
% [n, i] = histc of a scalar; the display of eye(n) (a diagonal matrix)
function xhandlecapture()
  for k = 1:4
    switch k
      case 1
        c = [1 2 3];
        fh = @(x) polyval(c, x);
      case 2
        fh = @(x) x + 10;
      case 3
        c = [2 0 0 1];
        fh = @(x) polyval(c, x);
      otherwise
        s = 5;
        fh = @(x) x * s;
    end
    c = 0; s = 0;
    fprintf('%g %g\n', fh(3), apply(fh, 2));
  end
  G = @(x) x.^2 + 1;
  z = mull(G, zeros(1, 2));
  for i = 1:2
    fprintf('%g %g\n', real(z(i)), imag(z(i)));
  end
  fprintf('%g %g\n', F(2), f(2));
  [n, i] = histc(2.5, [-inf, 1 2 3, inf]);
  disp(n'); disp(i)
  for m = 1:2
    E = eye(m)
  end
end
function y = apply(g, x)
  y = g(x) * 2;
end
function Z = mull(G, Z)
  for I = 1:length(Z)
    ZERO = Z(I);
    [FZ, Z] = dfl(G, ZERO + .5, Z);
    C = FZ - 3;
    SQR = sqrt(C);
    if real(C)*real(SQR) + imag(C)*imag(SQR) < 0, ZERO = ZERO + SQR; else ZERO = ZERO - SQR; end
    [FZ, Z] = dfl(G, ZERO, Z);
    Z(I) = ZERO;
  end
end
function [FZ, Z] = dfl(G, ZERO, Z)
  FZ = G(ZERO);
end
function y = F(x)
  y = 10 * x;
end
function y = f(x)
  y = x - 1;
end
