% a function handle chosen at run time (named functions and an anonymous one), called and passed to another function; cross of matrices along a dimension
function xhandledispatch()
  for k = 1:3
    if (k == 1)
      fh = @sq;
    elseif (k == 2)
      fh = @(x) x + 10;
    else
      fh = @cube;
    end
    fprintf('%g %g\n', fh(3), apply(fh, 2));
  end
  a = [1 2 3; 4 5 6]; b = [7 8 10; 1 0 2];
  disp(cross(a, b)); disp(cross(a', b')); disp(cross(a, b, 2))
end
function y = apply(f, x)
  y = f(x) * 2;
end
function y = sq(x)
  y = x^2;
end
function y = cube(x)
  y = x^3;
end
