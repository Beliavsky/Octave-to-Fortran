% x = []; x.f = ...: an empty value that becomes a struct
function xemptystruct()
  opts = [];
  opts.tol = 1e-6;
  opts.name = 'run';
  show(opts);
  for k = 1:2
    h = [];
    h.k = k;
    disp(h.k * 10)
  end
end
function show(o)
  fprintf('%g %s\n', o.tol, o.name);
end
