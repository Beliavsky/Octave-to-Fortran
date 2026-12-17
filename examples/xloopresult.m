% a function result that is first [], then a loop variable, returned from inside the
% loop (also in a copy of the function pruned for fewer arguments)
function xloopresult()
  [c, k] = findit([3 5 7], 5); disp(k); disp(c)
  [c, k] = findit([3 5 7], 4); disp(isempty(k))
  [c, k] = findit([3 5 7], 7, [2 3]); disp(k)
end
function [c, index] = findit(w, t, r)
  c = [];
  index = [];
  if (nargin < 3)
    r(1) = 1;
    r(2) = numel(w);
  end
  for index = r(1):r(2)
    c = w(index);
    if (c == t)
      return
    end
  end
  index = [];
end
